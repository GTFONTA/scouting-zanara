"""Fase 6, paso 1: baja el padrón de parcelas de un partido desde el WFS público de ARBA (IDERA) a disco.

    python tools/fase6_padron.py                 # San Isidro (partido 097)
    python tools/fase6_padron.py --partido 097 --slug san_isidro

Baja dos capas, paginadas y despacio (una consulta cada `--pausa` segundos, nunca en paralelo):
  idera:Parcela         polígono, superficie (ara1), partida (pda), nomenclatura (cca)
  idera:Lado_Catastral  un punto por lado (en su mitad), largo (lzn), tipo (FRENTE / CONTRAFRENTE / COSTADO)
Coordenadas en el sistema nativo de ARBA (EPSG:5347, metros), así no hay que reproyectar.

Salida (fuera de git, se regenera; la idea es actualizarla una vez por mes):
  data/padron/<slug>_parcelas.json.gz
  data/padron/<slug>_lados.json.gz
"""

import argparse
import gzip
import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
WFS = "https://geo.arba.gov.ar/geoserver/idera/wfs"


def _get(session: requests.Session, params: dict, tries: int = 4) -> dict:
    for attempt in range(tries):
        try:
            resp = session.get(WFS, timeout=180, params={"service": "WFS", "version": "2.0.0",
                                                         "request": "GetFeature", "outputFormat": "application/json",
                                                         **params})
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as e:
            if attempt == tries - 1:
                raise
            wait = 30 * (attempt + 1)
            print(f"   error ({type(e).__name__}: {str(e)[:100]}), reintento en {wait} s", flush=True)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def download(layer: str, cql: str, page: int, pause: float) -> list[dict]:
    session = requests.Session()
    total = int(_get(session, {"typeNames": layer, "CQL_FILTER": cql, "count": 1})["numberMatched"])
    print(f"{layer}: {total} elementos", flush=True)
    feats: dict[str, dict] = {}
    start = 0
    while start < total:
        time.sleep(pause)
        fc = _get(session, {"typeNames": layer, "CQL_FILTER": cql, "count": page, "startIndex": start,
                            "sortBy": "cca"})
        got = fc["features"]
        if not got:
            print(f"ATENCIÓN: página vacía en {start}; se corta", flush=True)
            break
        for f in got:
            feats[f["id"]] = f
        start += len(got)          # the server caps a page (1.000 at ARBA) whatever `count` asks
        if len(feats) % 10000 < len(got) or start >= total:
            print(f"   {min(start, total)}/{total} (únicos: {len(feats)})", flush=True)
    if len(feats) < total:
        print(f"ATENCIÓN: {total - len(feats)} elementos repetidos o faltantes en el paginado", flush=True)
    return list(feats.values())


def _round(coords):
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], 2), round(coords[1], 2)]
    return [_round(c) for c in coords]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--partido", default="097")
    ap.add_argument("--slug", default="san_isidro")
    ap.add_argument("--pausa", type=float, default=1.0)
    a = ap.parse_args()
    out = ROOT / "data" / "padron"
    out.mkdir(parents=True, exist_ok=True)

    parcels = download("idera:Parcela", f"pda LIKE '{a.partido}%'", 1000, a.pausa)
    rows = [{"cca": f["properties"]["cca"], "pda": f["properties"]["pda"], "area": f["properties"].get("ara1"),
             "tpa": f["properties"].get("tpa"), "geom": {"type": f["geometry"]["type"],
                                                         "coordinates": _round(f["geometry"]["coordinates"])}}
            for f in parcels if f.get("geometry")]
    with gzip.open(out / f"{a.slug}_parcelas.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"parcelas guardadas: {len(rows)}", flush=True)

    sides = download("idera:Lado_Catastral", f"cca LIKE '{a.partido}%'", 1000, a.pausa)
    rows = [{"cca": f["properties"]["cca"], "tdl": f["properties"]["tdl"], "lzn": f["properties"]["lzn"],
             "feo": f["properties"].get("feo"), "xy": _round(f["geometry"]["coordinates"])}
            for f in sides if f.get("geometry")]
    with gzip.open(out / f"{a.slug}_lados.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"lados guardados: {len(rows)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
