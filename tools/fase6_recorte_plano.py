"""Fase 6: recorte del plano de zonificación 2022 alrededor de una parcela, con la parcela dibujada en azul, para
mirar a mano qué zona y qué radio rotula el plano (cuando la capa de zonas y el rótulo del plano no coinciden).

    python tools/fase6_recorte_plano.py runs/<corrida>/resultado.csv [--solo-conflictos] [--salida DIR]
    python tools/fase6_recorte_plano.py --partidas 097012345,097012346 [--salida DIR]

Salida: un PNG por aviso (o por grupo de partidas) en DIR (por defecto runs/fase6_recortes/).
"""

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pymupdf
import yaml
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.calculadora import Calculadora, map_label  # noqa: E402
from src.padron import Padron  # noqa: E402

PLANO = ROOT / "data" / "fuentes" / "plano-de-zonificacion.pdf"
T = np.load(ROOT / "tools" / "georef_plano_T.npy")
A = np.linalg.inv(np.vstack([T, [0, 0, 1]]))


def to_pdf(x: float, y: float) -> tuple[float, float]:
    """EPSG:5347 metres -> PDF points of the plano (the inverse of the Fase 0 georeference)."""
    return A[0, 0] * x + A[0, 1] * y + A[0, 2], -(A[1, 0] * x + A[1, 1] * y + A[1, 2])


def crop(page, g, out: Path, title: str, margin_m: float = 300, dpi: int = 1000) -> None:
    pts = [to_pdf(x, y) for x, y in (g.exterior.coords if g.geom_type == "Polygon" else
                                      [c for p in g.geoms for c in p.exterior.coords])]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    scale = abs(np.linalg.det(A[:2, :2])) ** 0.5            # PDF points per metre
    m = margin_m * scale
    clip = pymupdf.Rect(min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m)
    z = dpi / 72
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=clip, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3)[:, :, ::-1].copy()
    poly = np.array([[(x - clip.x0) * z, (y - clip.y0) * z] for x, y in pts], dtype=np.int32)
    cv2.polylines(img, [poly], True, (255, 80, 0), 4)
    cv2.putText(img, title[:90], (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 200), 2)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("resultado", nargs="?")
    ap.add_argument("--partidas")
    ap.add_argument("--solo-conflictos", action="store_true")
    ap.add_argument("--salida", default=str(ROOT / "runs" / "fase6_recortes"))
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    z, c = cfg["zonificacion"], cfg["parcela"]
    pad = Padron(c["padron"], ROOT / z["calles_geojson"], ROOT, ROOT / z["zonas_geojson"], c.get("parametros"))
    calc = Calculadora(pad, c["padron"])
    by_pda = {p["pda"]: i for i, p in enumerate(pad.parcels)}
    page = pymupdf.open(PLANO)[0]
    jobs = []
    if a.partidas:
        jobs.append(("partidas", a.partidas.split(",")))
    if a.resultado:
        df = pd.read_csv(a.resultado)
        df = df[(df.ubicacion_catastral == "confirmada") & df.partidas_catastro.notna()]
        df = df[df.resultado.isin(["oportunidad", "casi", "gran_predio"]) | df.get("ranking", pd.Series(dtype=str)).notna()]
        jobs += [(f"{r.direccion}", str(r.partidas_catastro).split()) for r in df.itertuples()]
    done = set()
    for name, pdas in jobs:
        idx = [by_pda[p] for p in pdas if p in by_pda]
        if not idx or tuple(sorted(idx)) in done:
            continue
        done.add(tuple(sorted(idx)))
        g = unary_union([pad.parcels[i]["g"] for i in idx])
        zones = pad.zone_of(g)
        shown = calc.map_shows(g)
        layer = zones[0][0] if zones else "?"
        conflict = bool(shown) and map_label(layer) != shown.split(" radio")[0]
        if a.solo_conflictos and not conflict:
            continue
        title = f"{name} | capa: {layer} | rotulo: {shown or '-'}"
        safe = "".join(ch if ch.isalnum() else "_" for ch in name)[:50]
        crop(page, g, Path(a.salida) / f"{safe}_{pdas[0]}.png", title)
        print(("CONFLICTO " if conflict else "") + title)


if __name__ == "__main__":
    main()
