"""Georreferencia del plano de zonificación 2022 contra las parcelas de ARBA (17/12/2026).

La transformación de Fase 0 (`tools/georef_plano_T.npy`) se ajustó contra el contorno del partido de UrbaSIG.
Un contorno no fija bien la escala ni el corrimiento en el interior: comparando las manzanas que dibuja el plano
con las parcelas de ARBA, las zonas quedaban corridas ~120 m en el noroeste (Boulogne / Panamericana) y ~10 m en
el sudeste, con un error de escala de ~1% (Gonzalo lo vio en el mapa: los corredores comerciales caían sobre la
manzana de al lado).

Este script:
  1. dibuja los bordes de las manzanas de ARBA (data/padron/san_isidro_parcelas.json.gz) en píxeles del plano con
     la transformación vigente,
  2. toma las líneas finas oscuras del plano (black-hat: bordes de manzana grises del plano),
  3. busca el corrimiento de cada mosaico de 700 px (~1,5 km, así entran avenidas y diagonales y no se confunde
     con la manzana de al lado) en ±80 px (~170 m),
  4. ajusta una afín robusta píxel del plano -> píxel de la transformación vigente, y la compone con ella.
Sale la nueva `tools/georef_plano_T.npy` (la anterior queda en `--respaldo`) y el residuo por mosaico.

    python tools/georef_plano_arba.py [--respaldo tools/georef_plano_T_contorno_2026-09.npy] [--no-guardar]

Después hay que rehacer las capas: `python tools/fase6_sectores.py` y `python tools/fase6_sectores.py --radios`.
"""

import argparse
import gzip
import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fase0_vectorizar_plano as f0  # noqa: E402

ROOT = f0.ROOT
T_PATH = ROOT / "tools" / "georef_plano_T.npy"
PLANO = ROOT / "data" / "fuentes" / "plano-de-zonificacion.pdf"
PARCELAS = ROOT / "data" / "padron" / "san_isidro_parcelas.json.gz"
PT = f0.PT_PER_PX
TILE, STEP, SEARCH = 700, 175, 80
MIN_PEAK, MIN_SHARP = 0.25, 0.03


def arba_block_edges(T, shape):
    """Bordes de manzana (unión de parcelas) de ARBA en píxeles del plano según T."""
    Ai = np.linalg.inv(T[:, :2])
    fill = np.zeros(shape, np.uint8)
    for p in json.load(gzip.open(PARCELAS)):
        for poly in p["geom"]["coordinates"]:
            c = np.array(poly[0])
            v = Ai @ (c.T - T[:, 2:3])
            cv2.fillPoly(fill, [np.round(np.stack([v[0] / PT, -v[1] / PT], 1)).astype(np.int32)], 1)
    fill = cv2.morphologyEx(fill, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
    return fill - cv2.erode(fill, np.ones((3, 3), np.uint8))


def plano_lines(raster):
    g = cv2.cvtColor(raster, cv2.COLOR_RGB2GRAY)
    bh = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, np.ones((5, 5), np.uint8)).astype(np.float32)
    bh[bh < 15] = 0
    return bh


def tile_shifts(edge, lines):
    A = cv2.GaussianBlur(edge.astype(np.float32) * 255, (0, 0), 3)
    B = cv2.GaussianBlur(lines, (0, 0), 3)
    h, w = edge.shape
    out = []
    for y in range(SEARCH, h - TILE - SEARCH, STEP):
        for x in range(SEARCH, w - TILE - SEARCH, STEP):
            if edge[y:y + TILE, x:x + TILE].mean() < 0.02:
                continue
            res = cv2.matchTemplate(B[y - SEARCH:y + TILE + SEARCH, x - SEARCH:x + TILE + SEARCH],
                                    A[y:y + TILE, x:x + TILE], cv2.TM_CCOEFF_NORMED)
            _, peak, _, loc = cv2.minMaxLoc(res)
            yy, xx = np.mgrid[:res.shape[0], :res.shape[1]]
            second = res[np.hypot(yy - loc[1], xx - loc[0]) > 10].max()
            if peak >= MIN_PEAK and peak - second >= MIN_SHARP:
                out.append((x + TILE / 2, y + TILE / 2, loc[0] - SEARCH, loc[1] - SEARCH))
    return np.array(out)


def fit_affine(o):
    """Afín píxel del plano -> píxel según la T vigente, descartando mosaicos que no siguen la tendencia."""
    x = o[:, :2]
    p = x + o[:, 2:4]
    P = np.hstack([p, np.ones((len(p), 1))])
    ok = np.ones(len(o), bool)
    for _ in range(6):
        G = np.linalg.lstsq(P[ok], x[ok], rcond=None)[0].T
        res = np.hypot(*(P @ G.T - x).T)
        ok = res < 3 * max(1.0, np.median(res[ok]))
    return G, res, ok


def compose(T, G):
    """T nueva: punto PDF (xp, yp) del plano -> metros EPSG:5347."""
    xs, ys = np.meshgrid(np.linspace(0, 5000, 6), np.linspace(0, 3600, 5))
    px = np.stack([xs.ravel(), ys.ravel(), np.ones(xs.size)], 1)
    old = px @ G.T
    m = (T[:, :2] @ np.stack([old[:, 0] * PT, -old[:, 1] * PT]) + T[:, 2:3]).T
    src = np.stack([px[:, 0] * PT, -px[:, 1] * PT, np.ones(len(px))], 1)
    return np.linalg.lstsq(src, m, rcond=None)[0].T


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--respaldo", default=str(ROOT / "tools" / "georef_plano_T_contorno_2026-09.npy"))
    ap.add_argument("--no-guardar", action="store_true")
    a = ap.parse_args()
    T = np.load(T_PATH)
    raster = f0.render_raster(pymupdf.open(PLANO)[0])
    edge = arba_block_edges(T, raster.shape[:2])
    o = tile_shifts(edge, plano_lines(raster))
    mpx = np.sqrt(abs(np.linalg.det(T[:, :2]))) * PT       # metros por píxel del plano
    d = np.hypot(o[:, 2], o[:, 3]) * mpx
    print(f"mosaicos: {len(o)}; corrimiento con la T vigente: mediana {np.median(d):.0f} m, máx {d.max():.0f} m")
    G, res, ok = fit_affine(o)
    r = res[ok] * mpx
    print(f"afín: {ok.sum()} mosaicos; residuo mediana {np.median(r):.1f} m, p95 {np.percentile(r, 95):.1f} m")
    Tn = compose(T, G)
    if abs(Tn - T).max() < 1e-3:
        print("la T vigente ya está alineada: no cambia")
        return
    if a.no_guardar:
        print(Tn)
        return
    if not Path(a.respaldo).exists():
        shutil.copy(T_PATH, a.respaldo)
    np.save(T_PATH, Tn)
    print(f"guardada {T_PATH} (anterior en {a.respaldo})")


if __name__ == "__main__":
    main()
