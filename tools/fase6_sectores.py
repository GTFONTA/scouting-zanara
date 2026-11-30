"""Fase 6: zone limits from the 12 sector plans of the C.O.U. (Boletín Oficial Extra 1173, Cap. III, pages 241-252).

The 2022 general plano (Fase 0 source) is "referencial": between zones of the same colour (Rm1 / Rmb2 / Rm3, Ec /
EH...) it often draws no limit, so Fase 0 found regions with several labels and gave the whole region the label
with the highest FOT (asignacion "etiqueta_conflicto": 1.219 ha, 564 of them under another label of the plano).
Narrow strips (Rm1 radio 22 along Paraná) are also dropped as too small, and their label then votes in the big
neighbour. The sector plans (1:17.000, 300 dpi scans) draw those limits as thin black lines. This tool:
  1. rebuilds the Fase 0 segmentation of the 2022 general plano exactly as it is (same regions, same labels),
  2. georeferences each sector plan against it (SIFT + RANSAC homography, ~1 m) and takes its black lines
     (max channel < DARK, long connected pieces only: text glyphs are small blobs),
  3. ONLY inside the conflict regions: a label of another colour (a plaza "Ec" or an "ID" block that Fase 0
     dropped as too small) takes back the pixels of its own colour around it; the rest of the region is cut with
     the sector-plan lines, keeping small pieces, and each piece takes the label(s) of the region's colour printed
     in it (several: split between them, each pixel to the nearest label); a piece without a label takes its
     labelled neighbour's. Every other region is left exactly as Fase 0 drew it.
Zone names come from the 2022 plano; the sector plans (2019) only add limits.
  4. Ca1 / Ca1C: Ca1C is the Ca1 corridor inside the Área Central. Where each stretch ends is only in the plans of
     the central areas (pages 254-257, which do not georeference well): data/ca1c_san_isidro.yaml has each stretch
     from street to street, and the corridor within ancho_m of its axis takes Ca1C and that radio; Ca1C left
     outside the stretches becomes Ca1 (with the radio of the nearest Ca1).

    python tools/fase6_sectores.py [--boletin boletin_1173.pdf] [--salida data/zonas_san_isidro.geojson] [--debug DIR]

With --boletin the lines are taken again from the PDF (48 MB, not kept in the repo:
https://boletines.sanisidro.gob.ar/uploads/boletin/BOLETIN_EXTRA_1173_TEXTO_ORDENADO_DEL_CODIGO_DEL_ORDENAMIENTO_URBANO.pdf)
and saved in data/fuentes/limites_planos_sectores_1173.png (in general plano pixels); without it, that file is used.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fase0_vectorizar_plano as f0  # noqa: E402
import fase6_radios  # noqa: E402

ROOT = f0.ROOT
PLANO = ROOT / "data" / "fuentes" / "plano-de-zonificacion.pdf"
FIRST_PAGE = 241                     # Plano 1; Plano 12 is page 252
NATIVE = 300 / 72                    # the sheets are 300 dpi scans
FRAME = pymupdf.Rect(76, 162, 520, 718)   # map frame of the sheets, page points
INSET = 12                           # px: drop the frame's own border
SCALE = 0.68                         # 1:17.000 at 300 dpi -> general plano pixels (for the feature matching)
DARK = 100                           # limit lines ~50-65, block outlines ~170, background ~250
MIN_EXTENT = 120                     # px (~170 m): shorter dark pieces are text
MIN_INLIERS = 20
MIN_PIECE_PX = 40                    # ~170 m2: smaller pieces (gaps between letters, double lines) are filled
SOURCE = "límites de los planos de sectores (B.O. Extra 1173)"
BARRIERS = ROOT / "data" / "fuentes" / "limites_planos_sectores_1173.png"


def georef(doc, gen_gray):
    sift = cv2.SIFT_create(nfeatures=40000)
    kg, dg = sift.detectAndCompute(gen_gray, None)
    bf = cv2.BFMatcher()
    out = {}
    for n in range(1, 13):
        pix = doc[FIRST_PAGE - 1 + n - 1].get_pixmap(matrix=pymupdf.Matrix(NATIVE, NATIVE), clip=FRAME, alpha=False)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3).copy()          # RGB
        small = cv2.resize(img, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA)
        ks, ds = sift.detectAndCompute(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), None)
        good = [m for m, m2 in bf.knnMatch(ds, dg, k=2) if m.distance < 0.75 * m2.distance] if ds is not None else []
        if len(good) < MIN_INLIERS:
            print(f"plano {n}: {len(good)} coincidencias, se saltea")
            continue
        src = np.float32([ks[m.queryIdx].pt for m in good]) / SCALE
        dst = np.float32([kg[m.trainIdx].pt for m in good])
        H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 4.0)
        inl = int(mask.sum())
        if inl < MIN_INLIERS:
            print(f"plano {n}: {inl} puntos firmes, se saltea")
            continue
        err = np.linalg.norm(cv2.perspectiveTransform(src[mask.ravel() == 1][None], H)[0] - dst[mask.ravel() == 1], axis=1)
        print(f"plano {n}: {inl} puntos firmes, error mediano {np.median(err):.2f} px")
        out[n] = (img, H)
    return out


def lines_of(img):
    """Long black lines of a sector sheet (zone and radio limits), as a 0/1 mask."""
    dark = (img.max(axis=2) < DARK).astype(np.uint8)
    dark[:INSET], dark[-INSET:], dark[:, :INSET], dark[:, -INSET:] = 0, 0, 0, 0
    n, lab, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    keep = np.zeros(n, bool)
    keep[1:] = np.maximum(stats[1:, cv2.CC_STAT_WIDTH], stats[1:, cv2.CC_STAT_HEIGHT]) >= MIN_EXTENT
    return keep[lab].astype(np.uint8)


def colour_index(raster):
    """Nearest palette centre of each pixel, as in f0.segment (median-blurred raster)."""
    med = cv2.medianBlur(raster, f0.MEDIAN)
    centres = np.array([c for cols in f0.PALETTE.values() for c in cols], np.float32)
    idx = np.empty(med.shape[:2], np.int32)
    for r0 in range(0, med.shape[0], 500):
        blk = med[r0:r0 + 500].reshape(-1, 1, 3).astype(np.float32)
        idx[r0:r0 + 500] = ((blk - centres[None]) ** 2).sum(-1).argmin(1).reshape(-1, med.shape[1])
    return idx


def centres_of(families):
    """Palette centre indices of some families; for green_white only the green (white is also streets)."""
    out, k = [], 0
    for fam, cols in f0.PALETTE.items():
        for c in cols:
            if fam in families and (fam != "green_white" or c == (217, 233, 202)):
                out.append(k)
            k += 1
    return out


def voted_region(full, reg_family, l):
    """The region a label votes for, as in f0.assign (same colour family first)."""
    R = f0.LABEL_RADIUS_PX
    yy, xx = np.ogrid[-R:R + 1, -R:R + 1]
    disk = xx ** 2 + yy ** 2 <= R ** 2
    x, y = int(l["x"]), int(l["y"])
    win = full[max(0, y - R):y + R + 1, max(0, x - R):x + R + 1]
    cnt = Counter(win[disk[:win.shape[0], :win.shape[1]] & (win > 0)].tolist())
    ok = [(r, c) for r, c in cnt.items() if reg_family.get(r) in f0.family_of(l["zona"])]
    return max(ok, key=lambda t: t[1])[0] if ok else int(full[y, x])


def resolve(full, reg_family, zone_of, labels, barrier, cidx, radios=False):
    """Cut each conflict region with the sector-plan lines and give each piece its own label(s). radios: the
    radio layer (a region is in conflict if its labels name more than one zona + radio, not just one zona)."""
    key = (lambda x: (x["zona"], x["radio"])) if radios else (lambda x: x["zona"])
    out = full.copy()
    nxt = int(full.max()) + 1
    stats = Counter()
    by_region = defaultdict(list)
    for l in labels:
        by_region[voted_region(full, reg_family, l)].append(l)
    for r, (zona, radio, how) in list(zone_of.items()):
        if radios:
            fam0 = reg_family.get(r, "")
            if len({key(l) for l in by_region.get(r, []) if fam0 in f0.family_of(l["zona"])}) < 2 and "conflicto" not in how:
                continue
        elif "conflicto" not in how:
            continue
        mask = full == r
        ys0, xs0 = np.nonzero(mask)
        y0, y1, x0, x1 = ys0.min(), ys0.max() + 1, xs0.min(), xs0.max() + 1
        m = mask[y0:y1, x0:x1]
        pieces, n = ndi.label(m & (barrier[y0:y1, x0:x1] == 0))
        sizes = np.bincount(pieces.ravel(), minlength=n + 1)
        pieces[np.isin(pieces, np.nonzero(sizes < MIN_PIECE_PX)[0]) & (pieces > 0)] = 0
        if pieces.max() == 0:
            continue
        # every pixel of the region (barrier, tiny pieces) to its nearest kept piece
        _, (iy, ix) = ndi.distance_transform_edt(pieces == 0, return_indices=True)
        pieces = np.where(m, pieces[iy, ix], 0)
        own = by_region.get(r, [])
        fam = reg_family.get(r, "")
        # APP1 and APP2 are two greys the plano barely tells apart: one family here
        app = fam in ("grey_dark", "grey_mid")
        same = [l for l in own if fam in f0.family_of(l["zona"]) or (app and l["zona"].startswith("APP"))]
        zone_local, assigned, k = {}, np.zeros(m.shape, np.int32), 1
        # labels of another colour: the connected pixels of their own colour next to them (plaza, ID block),
        # or nothing if its own region holds it
        for l in own:
            if l in same:
                continue
            fam_c = centres_of(f0.family_of(l["zona"]))
            cand = m & np.isin(cidx[y0:y1, x0:x1], fam_c)
            comp, nc = ndi.label(cand)
            if not nc:
                continue
            ly, lx = int(l["y"]) - y0, int(l["x"]) - x0
            _, (cy, cx) = ndi.distance_transform_edt(comp == 0, return_indices=True)
            ly, lx = min(max(ly, 0), m.shape[0] - 1), min(max(lx, 0), m.shape[1] - 1)
            if np.hypot(cy[ly, lx] - ly, cx[ly, lx] - lx) > 2 * f0.LABEL_RADIUS_PX:
                continue
            sel = comp == comp[cy[ly, lx], cx[ly, lx]]
            if sel.sum() < MIN_PIECE_PX:
                continue
            assigned[sel] = k
            zone_local[k] = (l["zona"], l["radio"], "sectores_1173_color")
            k += 1
            stats["otro color"] += 1
        pieces[assigned > 0] = 0
        if pieces.max():
            _, (iy, ix) = ndi.distance_transform_edt(pieces == 0, return_indices=True)
        if not same:                     # nothing of the region's own colour: it keeps its Fase 0 zone
            same = [{"zona": zona, "radio": radio, "x": xs0.mean(), "y": ys0.mean()}]
        at = defaultdict(list)
        for l in same:
            ly, lx = int(l["y"]) - y0, int(l["x"]) - x0
            if 0 <= ly < m.shape[0] and 0 <= lx < m.shape[1] and pieces[ly, lx]:
                at[int(pieces[ly, lx])].append(l)
            else:                                           # label just outside the region: nearest piece
                ly, lx = min(max(ly, 0), m.shape[0] - 1), min(max(lx, 0), m.shape[1] - 1)
                at[int(pieces[iy[ly, lx], ix[ly, lx]])].append(l)
        for p in range(1, int(pieces.max()) + 1):
            sel = pieces == p
            if not sel.any() or p not in at:
                continue
            ls = at[p]
            if len({key(x) for x in ls}) == 1:
                assigned[sel] = k
                zone_local[k] = (ls[0]["zona"], next((x["radio"] for x in ls if x["radio"]), ""), "sectores_1173")
                k += 1
                stats["un rótulo"] += 1
                continue
            yy, xx = np.nonzero(sel)
            pts = np.array([(x["x"] - x0, x["y"] - y0) for x in ls])
            near = ((xx[:, None] - pts[None, :, 0]) ** 2 + (yy[:, None] - pts[None, :, 1]) ** 2).argmin(1)
            for i, l in enumerate(ls):
                s = near == i
                if s.any():
                    assigned[yy[s], xx[s]] = k
                    zone_local[k] = (l["zona"], l["radio"], "sectores_1173_dividida")
                    k += 1
            stats["varios rótulos"] += 1
        if not zone_local:
            continue
        # pieces without a label: the nearest labelled piece of the same region
        unl = m & (assigned == 0) & (pieces > 0)
        if unl.any():
            _, (iy2, ix2) = ndi.distance_transform_edt(assigned == 0, return_indices=True)
            src = assigned[iy2, ix2]
            relabel = {}
            for p in np.unique(pieces[unl]):
                if p == 0:
                    continue
                sel = (pieces == p) & unl
                s = Counter(src[sel].tolist()).most_common(1)[0][0]
                z = zone_local[s]
                relabel[p] = k
                zone_local[k] = (z[0], z[1], "sectores_1173_vecino")
                assigned[sel] = k
                k += 1
                stats["sin rótulo"] += 1
        sub = out[y0:y1, x0:x1]
        new_fam = fam
        if fam == "green_white":
            # f0.to_polygons opens green/white regions to drop roads drawn white; opened piece by piece it would
            # also eat the narrow pieces (holes in the layer): open the whole region once, here
            k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * f0.GREEN_OPEN_PX + 1,) * 2)
            pad = f0.GREEN_OPEN_PX + 1
            mm = np.pad(m.astype(np.uint8), pad)
            opened = cv2.morphologyEx(mm, cv2.MORPH_OPEN, k_open)[pad:-pad, pad:-pad] > 0
            sub[m & ~opened] = 0
            assigned[~opened] = 0
            new_fam = "green_white_abierto"
        for kk, z in zone_local.items():
            sel = assigned == kk
            if sel.any():
                sub[sel] = nxt
                zone_of[nxt] = z
                reg_family[nxt] = new_fam
                nxt += 1
        zone_of.pop(r)
    return out, stats


def apply_ca1c(fc):
    """Step 4: Ca1C only on the stretches of data/ca1c_san_isidro.yaml; the rest of the corridor, Ca1."""
    import pyproj
    import yaml
    from shapely.geometry import mapping, shape
    from shapely.ops import linemerge, substring, transform, unary_union
    spec = yaml.safe_load((ROOT / "data" / "ca1c_san_isidro.yaml").read_text(encoding="utf-8"))
    to_m = pyproj.Transformer.from_crs(4326, 5347, always_xy=True).transform
    to_deg = pyproj.Transformer.from_crs(5347, 4326, always_xy=True).transform
    streets = defaultdict(list)
    for f in json.loads((ROOT / "data" / "calles_san_isidro.geojson").read_text(encoding="utf-8"))["features"]:
        streets[f["properties"].get("nombre") or ""].append(transform(to_m, shape(f["geometry"])))
    spans = []
    for s in spec["tramos"]:
        axis = linemerge(unary_union(streets[s["corredor"]]))
        lines = list(getattr(axis, "geoms", [axis]))
        best = None
        for line in lines:
            pa = [line.project(pt) for pt in _crossings(line, streets[s["desde"]])]
            pb = [line.project(pt) for pt in _crossings(line, streets[s["hasta"]])]
            for a in pa:
                for b in pb:
                    if 50 < abs(a - b) < 2000 and (best is None or abs(a - b) < best[0]):
                        best = (abs(a - b), line, min(a, b), max(a, b))
        if best is None:
            raise ValueError(f"Ca1C radio {s['radio']}: {s['desde']} / {s['hasta']} no cortan {s['corredor']}")
        seg = substring(best[1], best[2], best[3])
        spans.append((s["radio"], seg.buffer(spec["ancho_m"], cap_style=2), seg.buffer(spec["ancho_otras_m"], cap_style=2)))
        print(f"Ca1C radio {s['radio']}: {s['corredor']} entre {s['desde']} y {s['hasta']}, {best[0]:.0f} m")
    allspan = unary_union([g for _, g, _ in spans])
    feats = [(transform(to_m, shape(f["geometry"])).buffer(0), f["properties"]) for f in fc["features"]]
    ca1 = [(g, p["radio"]) for g, p in feats if p["zona"] == "Ca1" and p["radio"]]
    out, moved = [], Counter()
    for g, p in feats:
        touch = p["zona"] in ("Ca1", "Ca1C") or (p["zona"] == "Cma1" and p["asignacion"].startswith("sectores"))
        if not touch or not g.intersects(allspan):
            if p["zona"] == "Ca1C":                     # a Ca1C away from every stretch: Ca1
                radio = min(ca1, key=lambda t: t[0].distance(g))[1] if ca1 else ""
                out.append((g, {**p, "zona": "Ca1", "radio": radio, "asignacion": "areas_centrales_1173_fuera"}))
                moved["Ca1C fuera de los tramos"] += round(g.area)
            else:
                out.append((g, p))
            continue
        mine = p["zona"] in ("Ca1", "Ca1C")
        for radio, sp, sp_other in spans:
            part = g.intersection(sp if mine else sp_other)
            if part.area > 50:
                out.append((part, {**p, "zona": "Ca1C", "radio": radio, "asignacion": "areas_centrales_1173",
                                   "fuente": "planos de áreas centrales (B.O. Extra 1173)"}))
                moved[f"{p['zona']} -> Ca1C radio {radio}"] += round(part.area)
        rest = g.difference(allspan if mine else unary_union([o for _, _, o in spans]))
        if rest.area > 50:
            if p["zona"] == "Ca1C":
                radio = min(ca1, key=lambda t: t[0].distance(rest))[1] if ca1 else ""
                out.append((rest, {**p, "zona": "Ca1", "radio": radio, "asignacion": "areas_centrales_1173_fuera"}))
                moved["Ca1C fuera de los tramos"] += round(rest.area)
            else:
                out.append((rest, p))
    print("Ca1 / Ca1C (m2):", dict(moved))
    fc["features"] = [{"type": "Feature", "geometry": mapping(transform(to_deg, g)), "properties": p}
                      for g, p in out if not g.is_empty]
    return fc


def _crossings(line, pieces, near_m=60):
    """Where a street crosses the corridor; a street that stops short of it (a roundabout) counts if its nearest
    point is within near_m."""
    from shapely.ops import nearest_points
    out = []
    for g in pieces:
        x = _points(line.intersection(g))
        if x:
            out += x
        elif line.distance(g) <= near_m:
            out.append(nearest_points(line, g)[0])
    return out


def _points(g):
    if g.is_empty:
        return []
    if g.geom_type == "Point":
        return [g]
    if hasattr(g, "geoms"):
        return [q for x in g.geoms for q in _points(x)]
    return [g.representative_point()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--boletin")
    ap.add_argument("--salida", default=str(ROOT / "data" / "zonas_san_isidro.geojson"))
    ap.add_argument("--debug")
    ap.add_argument("--radios", action="store_true",
                    help="la capa de radios (data/radios_san_isidro.geojson) en vez de la de zonas")
    a = ap.parse_args()
    if a.radios and a.salida == str(ROOT / "data" / "zonas_san_isidro.geojson"):
        a.salida = str(ROOT / "data" / "radios_san_isidro.geojson")
    T = np.load(ROOT / "tools" / "georef_plano_T.npy")
    page = pymupdf.open(PLANO)[0]
    labels0 = f0.read_labels(page)
    raster = f0.render_raster(pymupdf.open(PLANO)[0])
    part = f0.partido_mask(raster)
    full, reg_family = f0.segment(raster, part)              # Fase 0, unchanged
    labels, _ = fase6_radios.read_labels(pymupdf.open(PLANO)[0])     # the same labels, with their radio
    zone_of = f0.assign(full, reg_family, labels if a.radios else labels0)
    gen_gray = cv2.cvtColor(raster, cv2.COLOR_RGB2GRAY)
    h, w = gen_gray.shape
    if a.boletin:
        sheets = georef(pymupdf.open(a.boletin), gen_gray)
        barrier = np.zeros((h, w), np.uint8)
        for n, (img, H) in sheets.items():
            m = cv2.dilate(lines_of(img) * 255, np.ones((2, 2), np.uint8))
            warped = cv2.warpPerspective(m, H, (w, h), flags=cv2.INTER_LINEAR)
            barrier |= (warped > 40).astype(np.uint8)
        barrier = cv2.dilate(barrier, np.ones((2, 2), np.uint8)) & part.astype(np.uint8)
        cv2.imwrite(str(BARRIERS), barrier * 255, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        print(f"líneas guardadas en {BARRIERS}")
    else:
        barrier = (cv2.imread(str(BARRIERS), cv2.IMREAD_GRAYSCALE) > 0).astype(np.uint8)
        assert barrier.shape == (h, w), "limites_planos_sectores_1173.png no corresponde al plano"
    full2, stats = resolve(full, reg_family, zone_of, labels, barrier, colour_index(raster), a.radios)
    print("regiones en conflicto partidas:", dict(stats))
    fc = apply_ca1c(f0.to_polygons(full2, zone_of, reg_family, T))
    for f in fc["features"]:
        if f["properties"]["asignacion"].startswith("sectores"):
            f["properties"]["fuente"] = SOURCE
    Path(a.salida).write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
    how = Counter(f["properties"]["asignacion"] for f in fc["features"])
    print(f"features {len(fc['features'])}, {dict(how)} -> {a.salida}")
    if a.debug:
        d = Path(a.debug)
        d.mkdir(parents=True, exist_ok=True)
        dbg = cv2.cvtColor(raster, cv2.COLOR_RGB2BGR)
        dbg[barrier > 0] = (0, 0, 255)
        cv2.imwrite(str(d / "barreras.png"), dbg)
        np.save(d / "regiones.npy", full2)


if __name__ == "__main__":
    main()
