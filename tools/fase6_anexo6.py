"""Fase 6: pulmones de manzana del Anexo VI del C.O.U. de San Isidro, georreferenciados sobre el padrón de ARBA.

Source: Boletín Oficial extra Nº 1034 (Decreto 3244/16), one vector sheet per block (data/fuentes/anexo6_pulmones/).
The sheet text uses a font with shifted codes (glyph = char - 30, space = 3): decoded here.

Each sheet draws the block's parcels with their numbers (1a, 2b, 3...), the same numbers as the ARBA nomenclatura
(parcela '000100A' = 1a). Georeference: similarity (scale, rotation, shift) from the parcel labels to the ARBA parcels,
refined by fitting the drawn lines to the ARBA parcel edges (trimmed ICP). The pulmón comes in three ways:
  verde   a green polygon (the pulmón itself)
  rojo    red dashed lines at distance E of each side: the pulmón is the inner cell they close
  texto   no drawing: 'no corresponde fijar pulmón' (fondo libre), 'Fondo Libre = 3,00m', or 'según fórmula'
Output: data/pulmones_anexo6_san_isidro.geojson (EPSG:4326), one feature per sheet (geometry null when there is no
drawn pulmón), with the sheet's notes so the result can show them.

Usage: python -I tools/fase6_anexo6.py data/fuentes/anexo6_pulmones/Boletin_Extra_1034_Anexo6_Pulmones.pdf [--png DIR]
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pymupdf
from pyproj import Transformer
from shapely.geometry import LineString, MultiLineString, Point, Polygon, mapping, shape
from shapely.ops import polygonize, transform, unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.calculadora import _anexo_key, _block_key  # noqa: E402

TO_GEO = Transformer.from_crs(5347, 4326, always_xy=True).transform
LABEL_RE = re.compile(r"^(\d{1,4})([a-z]{0,2})$")


# the text layer drops the accented lowercase letters ("Pulmn"): put back the words the sheets use
ACCENTS = {"Pulmn": "Pulmón", "pulmn": "pulmón", "segn": "según", "Ttulo": "Título", "verificarn": "verificarán",
           "Frmula": "Fórmula", "frmula": "fórmula", "Revisin": "Revisión", "tratndose": "tratándose",
           "mnimo": "mínimo", "cumplirn": "cumplirán", "tipologa": "tipología", "rea": "área", "reas": "áreas",
           "afectar": "afectará", "deber": "deberá", "debern": "deberán", "cumplir": "cumplirá", "dar": "dará",
           "tendr": "tendrá", "definir": "definirá", "Aplicacin": "Aplicación", "aplicndose": "aplicándose",
           "mximo": "máximo", "pblico": "público", "crtiterio": "criterio", "debindose": "debiéndose",
           "Parcelas": "Parcelas", "particularidad": "particularidad"}
ACCENTS.update({w + "in": w + "ión" for w in ("compensac", "conformac", "configurac", "afectac", "medic", "situac",
                                               "modificac", "ampliac", "reglamentac", "ubicac", "aplicac",
                                               "presentac", "Estac", "estac", "ocupac", "edificac", "construcc")})
ACCENT_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, ACCENTS), key=len, reverse=True)) + r")\b")


def dec(s: str) -> str:
    t = "".join(" " if ord(c) == 3 else chr(ord(c) + 30) if ord(c) < 0x80 else
                {0x91: "º", 0x9e: "'", 0x89: "'", 0xc4: "-", 0xa8: "Í"}.get(ord(c), "") for c in s)
    return ACCENT_RE.sub(lambda m: ACCENTS[m.group(1)], t)


def is_green(c) -> bool:
    return c is not None and c[1] > 0.45 and c[0] < 0.4 and c[2] < 0.4


def is_red(c) -> bool:
    return c is not None and c[0] > 0.7 and c[1] < 0.3 and c[2] < 0.3


def spans(page) -> list[dict]:
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                t = dec(s["text"]) if s["font"] == "SansSerif" else s["text"]
                if t.strip():
                    out.append({"t": t.strip(), "bbox": s["bbox"], "size": s["size"]})
    return out


def header(sp: list[dict]) -> tuple[str, str, str] | None:
    """(circ roman, sección, manzana text) from the title box: the big values under CIRCUNSC. / SECCION / MANZANA."""
    lab = {s["t"]: s for s in sp if s["t"] in ("CIRCUNSC.", "SECCION", "MANZANA")}
    if len(lab) < 2:
        return None
    y = max(s["bbox"][3] for s in lab.values())
    vals = sorted([s for s in sp if s["size"] > 15 and y - 2 < s["bbox"][1] < y + 40], key=lambda s: s["bbox"][0])
    vals = [s["t"] for s in vals]
    if len(vals) == 2:
        vals.append("")
    return tuple(vals[:3]) if len(vals) >= 3 else None


def block_keys(circ: str, secc: str, manz: str) -> list[tuple]:
    cs = f"{circ}-{secc}"
    out = []
    for part in re.split(r"\s+y\s+", manz.strip()):
        part = part.strip()
        if re.match(r"(?i)fr", part) or not part:
            m = re.search(r"(\d+|I+)$", part)
            n = {"I": 1, "II": 2, "III": 3}.get(m.group(1), m.group(1)) if m else 1
            out.append(_anexo_key(cs, f"fraccion {n}"))
        else:
            out.append(_anexo_key(cs, part))
    return out


def notes_text(sp: list[dict], y_box: float) -> str:
    rows = [s for s in sp if 8.5 < s["size"] < 10 and s["bbox"][1] < y_box]
    rows.sort(key=lambda s: (s["bbox"][0] > 300, round(s["bbox"][1])))
    skip = ("NOTA 1", "manzana son", "en cada caso", "FECHA")
    return " ".join(s["t"] for s in rows if not any(k in s["t"] for k in skip))


def label_parcel(t: str) -> str | None:
    m = LABEL_RE.match(t)
    if not m or len(m.group(2)) > 1:
        return None
    return f"{int(m.group(1)):04d}00{m.group(2).upper() or '0'}"


def paths(page, pred, kinds=("s", "fs", "f")) -> list[list[tuple]]:
    """Point lists of the drawing items whose stroke or fill passes `pred`. Each item list -> segments."""
    out = []
    for d in page.get_drawings():
        if d["type"] not in kinds or not (pred(d.get("color")) or pred(d.get("fill"))):
            continue
        segs = []
        for it in d["items"]:
            if it[0] == "l":
                segs.append((tuple(it[1]), tuple(it[2])))
            elif it[0] == "c":
                segs.append((tuple(it[1]), tuple(it[4])))
            elif it[0] == "re":
                r = it[1]
                pts = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1), (r.x0, r.y0)]
                segs += list(zip(pts[:-1], pts[1:]))
            elif it[0] == "qu":
                q = it[1]
                pts = [tuple(q.ul), tuple(q.ur), tuple(q.lr), tuple(q.ll), tuple(q.ul)]
                segs += list(zip(pts[:-1], pts[1:]))
        out.append({"segs": segs, "type": d["type"], "fill": d.get("fill"), "color": d.get("color")})
    return out


# ---------------------------------------------------------------- similarity fit (complex numbers: q = a p + b)
def to_c(xy) -> np.ndarray:
    xy = np.asarray(xy, float).reshape(-1, 2)
    return xy[:, 0] - 1j * xy[:, 1]           # PDF y grows downwards: flip it


SCALE = 0.352778        # m per PDF point: every sheet says ESCALA 1:1000 and is printed at that scale (1 pt = 0,3528 mm)


def fit(p: np.ndarray, q: np.ndarray, scale: float | None = SCALE) -> tuple[complex, complex]:
    """Least squares q = a p + b; with `scale` fixed only the rotation and the shift are fitted."""
    pm, qm = p.mean(), q.mean()
    a = np.sum(np.conj(p - pm) * (q - qm)) / np.sum(np.abs(p - pm) ** 2)
    if scale:
        a = scale * a / abs(a)
    return a, qm - a * pm


def robust_fit(p, q, min_pts=3):
    keep = np.ones(len(p), bool)
    for _ in range(6):
        if keep.sum() < min_pts:
            return None
        a, b = fit(p[keep], q[keep])
        r = np.abs(a * p + b - q)
        lim = max(3 * np.median(r[keep]), 6.0)
        new = r < lim
        if (new == keep).all():
            break
        keep = new
    if keep.sum() < min_pts:
        return None
    a, b = fit(p[keep], q[keep])
    return a, b, keep, np.abs(a * p + b - q)


def apply(a, b, xy) -> list[tuple[float, float]]:
    z = a * to_c(xy) + b
    return list(zip(z.real, z.imag))


def icp(a, b, sample_pdf: np.ndarray, edges, block, iters=12, trim=0.7):
    """Refine q = a p + b by fitting the sampled drawn lines to the ARBA parcel edges."""
    if len(sample_pdf) > 700:
        sample_pdf = sample_pdf[np.linspace(0, len(sample_pdf) - 1, 700).astype(int)]
    p = to_c(sample_pdf)
    err = None
    for _ in range(iters):
        z = a * p + b
        pts = [Point(v.real, v.imag) for v in z]
        near = block.buffer(4)
        sel = [i for i, pt in enumerate(pts) if near.contains(pt)]
        if len(sel) < 30:
            break
        q = np.array([complex(*edges.interpolate(edges.project(pts[i])).coords[0]) for i in sel])
        d = np.abs(q - z[sel])
        cut = np.quantile(d, trim)
        k = d <= cut
        a, b = fit(p[sel][k], q[k])
        err = float(np.sqrt(np.mean(d[k] ** 2)))
    share = None
    if err is not None:
        z = a * p + b
        pts = [Point(v.real, v.imag) for v in z]
        near = block.buffer(4)
        dd = [edges.distance(pt) for pt in pts if near.contains(pt)]
        share = float(np.mean(np.array(dd) < 1.0)) if dd else None
    return a, b, err, share


# ---------------------------------------------------------------- pulmón geometry
def green_polygon(page, a, b):
    """The green outline is drawn as thick filled strips plus a dotted hatch inside: join them and fill the holes."""
    parts = []
    for d in paths(page, is_green, kinds=("fs", "f")):
        pts = [d["segs"][0][0]] + [s[1] for s in d["segs"]] if d["segs"] else []
        if len(pts) >= 3:
            parts.append(Polygon(apply(a, b, pts)).buffer(0))
    hatch = [LineString(apply(a, b, s)).buffer(0.6) for d in paths(page, is_green, kinds=("s",)) for s in d["segs"]
             if s[0] != s[1]]
    if not parts and not hatch:
        return None
    u = unary_union(parts + hatch).buffer(0.8).buffer(-0.8)
    filled = [Polygon(g.exterior) for g in getattr(u, "geoms", [u]) if g.area > 5]
    out = unary_union(filled).buffer(-0.3) if filled else None
    return out if out is not None and not out.is_empty else None


def _ransac_lines(pts: np.ndarray, tol=0.4, min_in=6, min_span=6.0, max_lines=8):
    """Straight lines through many dash centres (the dashes themselves are slanted strips: their own angle lies)."""
    rng = np.random.default_rng(0)
    left, out = pts.copy(), []
    while len(left) >= min_in and len(out) < max_lines:
        best = None
        for _ in range(400):
            i, j = rng.choice(len(left), 2, replace=False)
            d = left[j] - left[i]
            L = np.hypot(*d)
            if L < 1.0:
                continue
            n = np.array([-d[1], d[0]]) / L
            inl = np.abs((left - left[i]) @ n) < tol
            if best is None or inl.sum() > best.sum():
                best = inl
        if best is None or best.sum() < min_in:
            break
        q = left[best]
        c = q.mean(axis=0)
        u = np.linalg.svd(q - c)[2][0]
        t = (q - c) @ u
        if t.max() - t.min() < min_span:
            left = left[~best]
            continue
        out.append((c, u))
        left = left[~best]
    return out


def red_polygon(page, a, b, block):
    """Inner cell(s) closed by the red dashed lines inside the block."""
    inner = block.buffer(-0.3)
    cents = []
    for d in paths(page, is_red, kinds=("s", "fs", "f")):
        if d["type"] == "s":
            for s in d["segs"]:
                ls = LineString(apply(a, b, s))
                if 0.2 < ls.length < 4 and inner.contains(ls.centroid):
                    cents.append(ls.centroid.coords[0])
        else:
            pts = [d["segs"][0][0]] + [s[1] for s in d["segs"]] if d["segs"] else []
            if len(pts) < 4:
                continue
            g = Polygon(apply(a, b, pts)).buffer(0)
            if 0.03 < g.area < 2.0 and inner.contains(g.centroid):
                cents.append(g.centroid.coords[0])
    if len(cents) < 12:
        return None
    big = max(block.bounds[2] - block.bounds[0], block.bounds[3] - block.bounds[1]) * 2
    lines = [LineString([tuple(c - u * big), tuple(c + u * big)]) for c, u in _ransac_lines(np.array(cents))]
    if len(lines) < 2:
        return None
    # each line is drawn at distance E from the side it is measured from: that is the smaller part of the block it
    # cuts off; the pulmón lies on the other side of every line. With 3 lines it stays open towards a side without
    # E (the calculator then uses the fondo libre for lots fronting that side).
    pul = block
    for ln in lines:
        halves = [h for h in polygonize(unary_union([ln, block.boundary])) if block.buffer(0.5).contains(h)]
        if not halves:
            continue
        (x0, y0), (x1, y1) = ln.coords
        n = np.array([-(y1 - y0), x1 - x0])
        side = lambda g: np.sign((np.array(g.representative_point().coords[0]) - [x0, y0]) @ n)
        pos = unary_union([h for h in halves if side(h) > 0])
        neg = unary_union([h for h in halves if side(h) < 0])
        if pos.is_empty or neg.is_empty:
            continue
        pul = pul.intersection(pos if pos.area >= neg.area else neg)
    return pul if not pul.is_empty and pul.area < 0.8 * block.area else None


def text_state(notes: str) -> str:
    n = notes.lower()
    if "no corresponde" in n or "no le corresponde" in n:
        return "fondo_libre_3" if re.search(r"fondo libre\s*=\s*3,00", n) else "sin_pulmon"
    return "formula"


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--out", default=str(ROOT / "data" / "pulmones_anexo6_san_isidro.geojson"))
    ap.add_argument("--png", help="folder for control maps (ARBA parcels + georeferenced sheet)")
    args = ap.parse_args()

    with gzip.open(ROOT / "data" / "padron" / "san_isidro_parcelas.json.gz", "rt", encoding="utf-8") as fh:
        parcels = [{"cca": r["cca"], "g": shape(r["geom"]).buffer(0)} for r in json.load(fh)]
    by_block = {}
    for p in parcels:
        by_block.setdefault(_block_key(p["cca"]), []).append(p)

    doc = pymupdf.open(args.pdf)
    feats, log = [], []
    for i in range(doc.page_count):
        page = doc[i]
        sp = spans(page)
        h = header(sp)
        if not h:
            continue
        circ, secc, manz = h
        keys = block_keys(circ, secc, manz)
        clave = f"{circ}-{secc} {manz or 'Fracción I'}"
        box = [s for s in sp if s["t"].startswith("ESCALA") or s["t"].startswith("FECHA")]
        y_box = max(s["bbox"][3] for s in box) + 5 if box else 400
        notes = notes_text(sp, y_box)
        zona = next((s["t"] for s in sp if "AFECTADA" in s["t"]), "")
        members = [p for k in keys for p in by_block.get(k, [])]
        props = {"clave": clave, "pagina_pdf": i + 1, "zona_lamina": zona, "notas": notes,
                 "claves_padron": ["-".join(k) for k in keys]}
        has_green = any(is_green(d.get("color")) or is_green(d.get("fill")) for d in page.get_drawings())
        has_red = any(is_red(d.get("color")) for d in page.get_drawings())
        modo = "verde" if has_green else "rojo" if has_red else "texto"
        props["modo"] = modo
        geom = None
        if modo == "texto":
            props["estado"] = text_state(notes)
        elif len(members) < 3:
            props["estado"] = "no_leido"
            props["motivo"] = f"{len(members)} parcelas en el padrón"
        else:
            block = unary_union([p["g"].buffer(0.5) for p in members]).buffer(-0.5)
            centers = {p["cca"][35:42]: p["g"].representative_point() for p in members}
            labs = [(label_parcel(s["t"]), s) for s in sp if 6 < s["size"] < 9 and s["bbox"][1] > y_box]
            labs = [(pid, s) for pid, s in labs if pid in centers]
            pdf = np.array([((s["bbox"][0] + s["bbox"][2]) / 2, (s["bbox"][1] + s["bbox"][3]) / 2) for _, s in labs])
            res = robust_fit(to_c(pdf), np.array([complex(centers[pid].x, centers[pid].y) for pid, _ in labs])) \
                if len(labs) >= 3 else None
            if res is None:
                props["estado"] = "no_leido"
                props["motivo"] = f"{len(labs)} números de parcela en común con ARBA"
            else:
                a, b, keep, r = res
                # samples along the black lines of the drawing (parcel and block edges)
                samp = []
                for d in paths(page, lambda c: c is not None and max(c) < 0.2, kinds=("s",)):
                    for (x0, y0), (x1, y1) in d["segs"]:
                        if min(y0, y1) < y_box:
                            continue
                        n = max(int(math.hypot(x1 - x0, y1 - y0) / 3), 1)
                        samp += [(x0 + (x1 - x0) * t / n, y0 + (y1 - y0) * t / n) for t in range(n + 1)]
                edges = unary_union([p["g"].boundary for p in members])
                a2, b2, err, share = icp(a, b, np.array(samp), edges, block) if len(samp) > 50 else (a, b, None, None)
                # the line fit can slip one parcel width along a row of equal lots: keep it only if the parcel
                # numbers still fall inside their own ARBA parcel at least as often as with the label fit
                own = {p["cca"][35:42]: p["g"].buffer(1.0) for p in members}

                def labels_in(a_, b_):
                    z = a_ * to_c(pdf) + b_
                    return float(np.mean([own[pid].contains(Point(v.real, v.imag)) for (pid, _), v in zip(labs, z)]))
                in_lab, in_icp = labels_in(a, b), labels_in(a2, b2)
                fit_used = "lineas"
                if in_icp < in_lab - 0.05:
                    a2, b2, fit_used = a, b, "etiquetas"
                props.update({"etiquetas": int(keep.sum()), "rms_etiquetas_m": round(float(np.sqrt(np.mean(r[keep] ** 2))), 2),
                              "rms_lineas_m": round(err, 2) if err is not None else None,
                              "lineas_a_1m": round(share, 2) if share is not None else None,
                              "etiquetas_en_su_parcela": round(max(in_lab, in_icp) if fit_used == "lineas" else in_lab, 2),
                              "ajuste": fit_used, "rotacion_grados": round(math.degrees(np.angle(a2)), 1)})
                geom = green_polygon(page, a2, b2) if modo == "verde" else red_polygon(page, a2, b2, block)
                if geom is not None:
                    geom = geom.intersection(block.buffer(1.0))
                    if geom.is_empty or geom.area < 10:
                        geom = None
                props["estado"] = "dibujo" if geom is not None else "no_leido"
                if geom is None:
                    props["motivo"] = "no se pudo cerrar el polígono del pulmón"
                else:
                    props["area_pulmon_m2"] = round(geom.area)
                    props["area_manzana_m2"] = round(block.area)
                if args.png:
                    _control_png(Path(args.png) / f"p{i + 1:03d}_{clave.replace(' ', '_')}.png", members, page,
                                 a2, b2, y_box, geom)
        feats.append({"type": "Feature", "properties": props,
                      "geometry": mapping(transform(TO_GEO, geom)) if geom is not None else None})
        log.append(props)
        print(f"p{i + 1:3d} {clave:22s} {modo:6s} {props['estado']:13s} "
              f"et={props.get('etiquetas', '-')} rms={props.get('rms_etiquetas_m', '-')}/{props.get('rms_lineas_m', '-')} "
              f"a1m={props.get('lineas_a_1m', '-')} dentro={props.get('etiquetas_en_su_parcela', '-')} {props.get('ajuste', '')} {props.get('motivo', '')}")
    out = {"type": "FeatureCollection",
           "name": "pulmones_anexo6_san_isidro",
           "fuente": "Boletín Oficial extra Nº 1034 (Decreto 3244/16), Municipalidad de San Isidro",
           "features": feats}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    from collections import Counter
    print(Counter(p["estado"] for p in log))


def _control_png(path: Path, members, page, a, b, y_box, geom) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(7, 7))
    for p in members:
        for g in getattr(p["g"], "geoms", [p["g"]]):
            ax.plot(*g.exterior.xy, color="#888", lw=1.4)
    for d in paths(page, lambda c: c is not None and max(c) < 0.2, kinds=("s",)):
        for s in d["segs"]:
            if min(s[0][1], s[1][1]) > y_box:
                xy = np.array(apply(a, b, s))
                ax.plot(xy[:, 0], xy[:, 1], color="k", lw=0.5)
    if geom is not None:
        for g in getattr(geom, "geoms", [geom]):
            ax.fill(*g.exterior.xy, color="#2eb800", alpha=0.45)
    ax.set_aspect("equal")
    ax.set_xticks([]), ax.set_yticks([])
    fig.tight_layout()
    fig.savefig(path, dpi=80)
    plt.close(fig)


if __name__ == "__main__":
    main()
