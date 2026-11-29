"""Phase 6: radio layer of the 2022 zoning map (which radio of its zone each region belongs to).

The map writes each radio under its zone label ("Cma3" / "Radio 3"). The Phase 0 parser only
looked for that line starting below the label's bottom edge, so it missed almost all of them.
This reruns the same segmentation as `fase0_vectorizar_plano.py` with a fixed pairing of
labels and radios, and writes one polygon per (zona, radio) region. Where several labels fall
in one region (a radio limit not drawn as a closed line) the region is split between them, so
the zone here can differ from `zonas_san_isidro.geojson`, which this does not touch: the
calculator only reads the radio of the zone it is evaluating.

Usage:
    python tools/fase6_radios.py data/fuentes/plano-de-zonificacion.pdf tools/georef_plano_T.npy
Output:
    data/radios_san_isidro.geojson  (zona, radio, asignacion)
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fase0_vectorizar_plano as f0  # noqa: E402

OUT = f0.ROOT / "data" / "radios_san_isidro.geojson"
RADIO_RE = re.compile(r"^(Radio|Sector)\s+(\w+)$", re.I)


def read_labels(page):
    """Zone labels as in Phase 0, each with the "Radio N" line drawn right under it."""
    words = page.get_text("words")
    lines = {}
    for w in words:
        lines.setdefault((w[5], w[6]), []).append(w)
    radios = []
    for ws in lines.values():
        ws = sorted(ws, key=lambda w: w[0])
        m = RADIO_RE.match(" ".join(w[4] for w in ws))
        if m:
            x0, y0 = min(w[0] for w in ws), min(w[1] for w in ws)
            x1, y1 = max(w[2] for w in ws), max(w[3] for w in ws)
            radios.append({"txt": m.group(2).lower(), "cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2, "used": False})
    labels = []
    for x0, y0, x1, y1, text, *_ in words:
        if not f0.LABEL_RE.match(text) or y1 > 790 or y0 < 80 or (x0 < 150 and y0 > 560):
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        # the radio line sits 5-12 pt under the label centre, centred on it
        below = [r for r in radios if 4 <= r["cy"] - cy <= 12 and abs(r["cx"] - cx) <= 20]
        best = min(below, key=lambda r: abs(r["cx"] - cx) + abs(r["cy"] - cy - 7), default=None)
        if best:
            best["used"] = True
        labels.append({"zona": text, "radio": best["txt"] if best else "",
                       "x": cx / f0.PT_PER_PX, "y": cy / f0.PT_PER_PX})
    return labels, [r for r in radios if not r["used"]]


def split_shared_regions(full, reg_family, labels, zone_of):
    """Some radio limits are not drawn as a closed thick line (central San Isidro, Ca1/Ca1-AC),
    so several labels land in one region. Split those regions between their labels, each pixel
    going to the nearest one (the label is printed inside its radio)."""
    R = f0.LABEL_RADIUS_PX
    yy, xx = np.ogrid[-R:R + 1, -R:R + 1]
    disk = xx ** 2 + yy ** 2 <= R ** 2
    voters = {}
    for l in labels:
        x, y = int(l["x"]), int(l["y"])
        win = full[max(0, y - R):y + R + 1, max(0, x - R):x + R + 1]
        d = disk[:win.shape[0], :win.shape[1]]
        cnt = Counter(win[d & (win > 0)].tolist())
        fam = f0.family_of(l["zona"])
        ok = [(r, c) for r, c in cnt.items() if reg_family.get(r) in fam]
        r = max(ok, key=lambda t: t[1])[0] if ok else int(full[y, x])
        if r:
            voters.setdefault(r, []).append(l)
    nxt = int(full.max()) + 1
    split = 0
    for r, ls in voters.items():
        keys = {(l["zona"], l["radio"]) for l in ls}
        if len(keys) < 2:
            continue
        ys, xs = np.nonzero(full == r)
        pts = np.array([(l["x"], l["y"]) for l in ls])
        near = ((xs[:, None] - pts[None, :, 0]) ** 2 + (ys[:, None] - pts[None, :, 1]) ** 2).argmin(1)
        for i, l in enumerate(ls):
            sel = near == i
            if not sel.any():
                continue
            full[ys[sel], xs[sel]] = nxt
            reg_family[nxt] = reg_family.get(r, "")
            zone_of[nxt] = (l["zona"], l["radio"], "etiqueta_dividida")
            nxt += 1
        zone_of.pop(r, None)
        split += 1
    return split


def main():
    pdf, t_path = sys.argv[1], sys.argv[2]
    T = np.load(t_path)
    labels, orphan = read_labels(pymupdf.open(pdf)[0])
    raster = f0.render_raster(pymupdf.open(pdf)[0])
    part = f0.partido_mask(raster)
    full, reg_family = f0.segment(raster, part)
    zone_of = f0.assign(full, reg_family, labels)
    n_split = split_shared_regions(full, reg_family, labels, zone_of)
    print(f"regiones con varios rótulos, divididas: {n_split}")
    fc = f0.to_polygons(full, zone_of, reg_family, T)
    OUT.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
    with_radio = sum(1 for l in labels if l["radio"])
    how = Counter((f["properties"]["radio"] != "", f["properties"]["asignacion"]) for f in fc["features"])
    print(f"labels {len(labels)} ({with_radio} con radio), radios sin zona {len(orphan)}: "
          f"{[r['txt'] for r in orphan]}")
    print(f"features {len(fc['features'])}: {dict(how)}")


if __name__ == "__main__":
    main()
