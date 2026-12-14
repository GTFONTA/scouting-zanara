"""Download the gated neighbourhoods of a partido from OpenStreetMap (run once; re-run to refresh).

Used by src/barrios_cerrados.py: a pin inside one of these polygons is a lot in a barrio cerrado.
Kept: landuse=residential polygons tagged residential=gated or access=private, and any named residential polygon
whose name is in the municipio's list (municipios/<slug>/barrios_cerrados.yaml, `nombres`); minus `excluir_osm`
and blocks of flats (residential=apartments / condominium) that are not in the list.

Usage:
    python tools/barrios_cerrados_osm.py tigre
Output:
    municipios/<slug>/barrios_cerrados.geojson   (one feature per barrio: nombre, fuente)
"""

import json
import sys
from pathlib import Path

import requests
import yaml
from shapely.geometry import LineString, Polygon, mapping
from shapely.ops import polygonize, unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.barrios_cerrados import short  # noqa: E402

OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]


def _geom(e: dict):
    if e["type"] == "way":
        pts = [(p["lon"], p["lat"]) for p in e.get("geometry") or []]
        return Polygon(pts).buffer(0) if len(pts) >= 4 else None
    lines = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]]) for m in e.get("members") or []
             if m.get("role") in ("outer", "") and len(m.get("geometry") or []) > 1]
    polys = list(polygonize(unary_union(lines))) if lines else []
    return unary_union(polys).buffer(0) if polys else None


def main(slug: str) -> None:
    folder = ROOT / "municipios" / slug
    conf = yaml.safe_load((folder / "barrios_cerrados.yaml").read_text(encoding="utf-8"))
    names = {short(n) for n in conf.get("nombres") or []}
    exclude = {short(n) for n in conf.get("excluir_osm") or []}
    query = f"""[out:json][timeout:180];
area["name"="{conf['osm_area']}"]["admin_level"="5"]->.p;
(way(area.p)["landuse"="residential"]["name"]; relation(area.p)["landuse"="residential"]["name"];
 way(area.p)["residential"="gated"]["name"]; relation(area.p)["residential"="gated"]["name"];);
out geom;"""
    for url in OVERPASS:
        try:
            r = requests.post(url, data={"data": query}, headers={"User-Agent": "zanara-scouting/0.1"}, timeout=240)
            r.raise_for_status()
            elements = r.json()["elements"]
            break
        except (requests.RequestException, ValueError) as e:
            print(f"{url}: {type(e).__name__}: {e}")
    else:
        sys.exit("Overpass no respondió")
    feats, missing = [], set(names)
    for e in elements:
        t = e.get("tags") or {}
        name = t.get("name") or ""
        n = short(name)
        gated = t.get("residential") == "gated" or t.get("access") == "private"
        listed = n in names
        if not name or n in exclude or not (gated or listed):
            continue
        if t.get("residential") in ("apartments", "condominium") and not listed:
            continue
        g = _geom(e)
        if g is None or g.is_empty:
            continue
        missing.discard(n)
        feats.append({"type": "Feature", "geometry": mapping(g),
                      "properties": {"nombre": name, "fuente": f"OSM {e['type']} {e['id']}" +
                                     (" (gated)" if gated else " (en la lista)")}})
    out = folder / "barrios_cerrados.geojson"
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False), encoding="utf-8")
    print(f"{len(feats)} polígonos -> {out}")
    print(f"de la lista sin polígono en OSM ({len(missing)}; se reconocen solo por el nombre): {', '.join(sorted(missing))}")
    unlisted = sorted({short(f['properties']['nombre']) for f in feats} - names)
    print(f"cerrados en OSM que no están en la lista ({len(unlisted)}): {', '.join(unlisted)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "tigre")
