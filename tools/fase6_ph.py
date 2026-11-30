"""Fase 6, paso 5: parcelas que probablemente sean propiedad horizontal (muchos dueños), para el englobamiento con
linderos que no están en venta: solo se informa un lindero que se le pueda comprar a un solo dueño (Gonzalo, 28/11/2026).

    python tools/fase6_ph.py                     # San Isidro

Dos fuentes, una consulta a cada una:
  ARBA (WFS de IDERA, idera:Subparcela): las unidades funcionales cargadas, con la nomenclatura de su parcela.
    En San Isidro son pocas (910), casi todas de barrios cerrados, así que no alcanza sola.
  OpenStreetMap (API Overpass): edificios building=apartments o de 3 pisos o más (building:levels).
La tercera fuente, los avisos de departamentos o PH sobre la parcela, sale de cada corrida (src/englobamiento.py).

Salida: data/ph_<slug>.json (en git; se regenera cuando haga falta)
  {"subparcelas": {cca_parcela: n}, "osm": [[lon, lat, tipo, pisos], ...], "fecha": ...}
"""

import argparse
import gzip
import json
import time
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
WFS = "https://geo.arba.gov.ar/geoserver/idera/wfs"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]


def subparcelas(partido: str) -> dict[str, int]:
    out: dict[str, int] = {}
    start = 0
    while True:
        resp = requests.get(WFS, timeout=180, params={
            "service": "WFS", "version": "2.0.0", "request": "GetFeature", "outputFormat": "application/json",
            "typeNames": "idera:Subparcela", "propertyName": "cca", "CQL_FILTER": f"cca LIKE '{partido}%'",
            "count": 1000, "startIndex": start, "sortBy": "cca"})
        resp.raise_for_status()
        fc = resp.json()
        for f in fc["features"]:
            k = f["properties"]["cca"][:42]          # the parcel's nomenclatura (the rest is the unidad funcional)
            out[k] = out.get(k, 0) + 1
        start += len(fc["features"])
        if not fc["features"] or start >= int(fc["numberMatched"]):
            return out
        time.sleep(5)


def osm_buildings(bbox: tuple[float, float, float, float]) -> list[list]:
    s, w, n, e = bbox
    q = (f"[out:json][timeout:180];("
         f"way[building=apartments]({s},{w},{n},{e});"
         f"way[building][\"building:levels\"~\"^([3-9]|[1-9][0-9])$\"]({s},{w},{n},{e});"
         f"relation[building=apartments]({s},{w},{n},{e}););out center tags;")
    for i, url in enumerate(OVERPASS):          # public mirrors: the next one if a server is busy
        try:
            resp = requests.post(url, data={"data": q}, timeout=240,
                                 headers={"User-Agent": "scouting-fase6/1.0 (consulta unica)"})
            resp.raise_for_status()
            break
        except requests.RequestException as e:
            print(f"   {url}: {type(e).__name__}", flush=True)
            if i == len(OVERPASS) - 1:
                raise
            time.sleep(20)
    out = []
    for el in resp.json()["elements"]:
        c = el.get("center")
        if not c:
            continue
        t = el.get("tags", {})
        try:
            levels = int(float(t.get("building:levels", "") or 0))
        except ValueError:
            levels = 0
        out.append([round(c["lon"], 6), round(c["lat"], 6), t.get("building", ""), levels])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--partido", default="097")
    ap.add_argument("--slug", default="san_isidro")
    a = ap.parse_args()
    from pyproj import Transformer
    parcels = json.loads(gzip.open(ROOT / "data" / "padron" / f"{a.slug}_parcelas.json.gz", "rt", encoding="utf-8").read())
    xs, ys = [], []
    for p in parcels[:: max(1, len(parcels) // 3000)]:
        ring = p["geom"]["coordinates"][0][0] if p["geom"]["type"] == "MultiPolygon" else p["geom"]["coordinates"][0]
        xs.append(ring[0][0]), ys.append(ring[0][1])
    tr = Transformer.from_crs(5347, 4326, always_xy=True)
    (w, s), (e, n) = tr.transform(min(xs), min(ys)), tr.transform(max(xs), max(ys))
    sub = subparcelas(a.partido)
    print(f"ARBA subparcelas: {sum(sub.values())} en {len(sub)} parcelas")
    time.sleep(5)
    osm = osm_buildings((round(s, 4), round(w, 4), round(n, 4), round(e, 4)))
    print(f"OpenStreetMap: {len(osm)} edificios de departamentos o de 3 pisos o más")
    out = ROOT / "data" / f"ph_{a.slug}.json"
    out.write_text(json.dumps({"fecha": date.today().isoformat(), "subparcelas": sub, "osm": osm},
                              ensure_ascii=False), encoding="utf-8")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
