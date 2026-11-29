"""Fase 6, paso 1: empareja los avisos de una corrida guardada con su parcela catastral, sin depender del pin, y mide.

    python tools/fase6_emparejar.py                                   # última corrida de San Isidro
    python tools/fase6_emparejar.py --corrida runs/2026-11-23_1030

No toca la corrida semanal, la Sheet ni el mail. Necesita el padrón (tools/fase6_padron.py).
Consulta la API Georef (Estado nacional) para ubicar la altura de cada dirección, en tandas de 500 y con caché
(data/cache_georef.json).

Salida en runs/fase6_paso1/:
  emparejamiento.csv   un aviso por fila: estado, candidatas, parcela, distancia al pin, zona de la parcela
  validacion.csv       los avisos que src/catastro.py ya había emparejado a <= 10 m del pin: ¿da la misma parcela?
  posibles_errores.csv zona corregida por la parcela, ubicación distinta del pin, título con otra zona
  resumen.txt
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.padron import Padron, generic_pins, georef_batch, georef_query  # noqa: E402

SKIP = re.compile(r"tipologia_excluida|fuera_del_partido|sin_superficie|sin_precio|precio_simbolico|"
                  r"superficie_implausible")


def _f(v):
    try:
        return float(v) if v not in (None, "", "nan") else None
    except ValueError:
        return None


def stated_dims(run: Path) -> dict[str, tuple[float | None, float | None]]:
    """Front and depth as the listing states them (portal fields, else its text), like src/normalize.py does before
    the cadastre overrides the front: id -> (frente, fondo)."""
    from src import fetch
    from src.main import MAPPERS
    from src.normalize import front_depth
    out = {}
    for portal, mapper in MAPPERS.items():
        if not (run / f"raw_{portal}.json").exists():
            continue
        for item in fetch.load_raw(run, portal):
            r = mapper(item)
            front, depth = [v / 100 if v and v >= 1000 else v for v in (r.get("frente_m"), r.get("fondo_m"))]
            if not front or not depth:
                f_txt, d_txt = front_depth(f"{r.get('titulo') or ''}\n{r.get('descripcion') or ''}",
                                           r.get("superficie_terreno_m2") or r.get("superficie_total_m2"))
                front, depth = front or f_txt, depth or d_txt
            if front:
                out[r["id"]] = (front, depth)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corrida", default=None)
    ap.add_argument("--slug", default="san_isidro")
    ap.add_argument("--departamento", default="San Isidro")
    a = ap.parse_args()
    runs = ROOT / "runs"
    run = Path(a.corrida) if a.corrida else max(p for p in runs.glob("2026-*") if (p / "resultado.csv").exists()
                                                and "reproceso" not in p.name)
    rows = list(csv.DictReader(open(run / "resultado.csv", encoding="utf-8-sig")))
    rows = [r for r in rows if not SKIP.search(r.get("motivo_descarte") or "")]
    print(f"corrida {run.name}: {len(rows)} avisos a emparejar", flush=True)

    padron = Padron(a.slug, ROOT / "data" / "calles_san_isidro.geojson", ROOT,
                    zonas_geojson=ROOT / "data" / "zonas_san_isidro.geojson")
    sin_calle = sum(1 for p in padron.parcels if not p["frentes"])
    print(f"padrón: {len(padron.parcels)} parcelas; sin calle pegada (internas o calle sin nombre): {sin_calle}",
          flush=True)

    cache_file = ROOT / "data" / "cache_georef.json"
    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    queries = {r["id"]: georef_query(r) for r in rows}
    georef_batch(list(queries.values()), a.departamento, "Buenos Aires", cache)
    cache_file.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    dims = stated_dims(run)
    for r in rows:                     # the same lot published twice: the measures of any of its publications
        ids = [r["id"]] + [i for i in re.split(r"[;,| ]+", r.get("ids_duplicados") or "") if i]
        r["_dims"] = next((dims[i] for i in ids if i in dims), (None, None))
    print(f"avisos con frente del aviso: {sum(1 for r in rows if r['_dims'][0])}, "
          f"con frente y fondo: {sum(1 for r in rows if r['_dims'][1])}", flush=True)

    generic = generic_pins(rows)
    print(f"pines genéricos (mismo pin en avisos de calles distintas): {len(generic)}, "
          f"{sum(1 for r in rows if r['lat'] and (round(float(r['lat']), 5), round(float(r['lon']), 5)) in generic)} avisos",
          flush=True)
    out = []
    for r in rows:
        is_generic = bool(r["lat"]) and (round(float(r["lat"]), 5), round(float(r["lon"]), 5)) in generic
        x = {"id": r["id"], "direccion": r["direccion"], "superficie_m2": _f(r["superficie_m2"]),
             "frente_aviso_m": r["_dims"][0], "fondo_aviso_m": r["_dims"][1],
             "lat": None if is_generic else _f(r["lat"]), "lon": None if is_generic else _f(r["lon"])}
        pts = cache.get(queries[r["id"]]) if queries[r["id"]] else None
        m = padron.match(x, pts or None)
        m0 = padron.match(x, pts or None, use_pin=False)        # the address alone: can we find a lot without the pin?
        zp = m.get("zonas_parcela") or []
        out.append({
            "id": r["id"], "url": r["url"], "titulo": r["titulo"], "resultado": r["resultado"], "via": r["via"],
            "direccion": r["direccion"], "precio_usd": r["precio_usd"], "superficie_m2": r["superficie_m2"],
            "frente_aviso_m": x["frente_aviso_m"], "fondo_aviso_m": x["fondo_aviso_m"],
            "filtro_medidas": m.get("filtro_medidas"), "pin_generico": is_generic, "estado": m["estado"], "ventana": m.get("ventana"),
            "calles": "; ".join(m["calles"]), "altura": m["altura"], "georef": len(pts or []),
            "candidatas": m["candidatas"], "candidatas_sin_frente": m.get("candidatas_sin_frente"),
            "partidas": " + ".join(m.get("partidas") or []),
            "partidas_candidatas": " | ".join("+".join(c) for c in m.get("partidas_candidatas") or []),
            "street_view_candidatas": " | ".join(m.get("street_view_candidatas") or []) if m["estado"] in (
                "ambigua", "probable_por_direccion", "pin_otra_calle") else "",
            "superficie_catastro": m.get("superficie_catastro"), "error_superficie": m.get("error_superficie"),
            "frente_catastro": m.get("frente_catastro"),
            "frentes_catastro": "; ".join(f"{n} {v}" for n, v in (m.get("frentes_catastro") or {}).items()),
            "pin_encuentra": m.get("pin_encuentra"), "pin_sobre_calle": m.get("pin_sobre_calle"),
            "estado_sin_pin": m0["estado"], "candidatas_sin_pin": m0["candidatas"],
            "partidas_candidatas_sin_pin": " | ".join("+".join(c) for c in m0.get("partidas_candidatas") or []),
            "dist_pin_m": m.get("dist_pin_m"), "lat_catastro": m.get("lat_catastro"),
            "lon_catastro": m.get("lon_catastro"),
            "zona_parcela": zp[0][0] if zp else None, "zonas_parcela": "; ".join(f"{z} {v:.0%}" for z, v in zp),
            "zona_pin": r.get("zona"), "zona_usada": r.get("zona_fot_usado"), "zona_unidades": r.get("zona_unidades"),
        })

    dest = runs / "fase6_paso1"
    dest.mkdir(exist_ok=True)
    _write(dest / "emparejamiento.csv", out)

    # validation against the parcels src/catastro.py found at <= 10 m of the pin
    old = json.loads((ROOT / "data" / "cache_catastro.json").read_text(encoding="utf-8"))
    val = []
    for o in out:
        c = (old.get(o["id"]) or {}).get("resultado")
        if not c or c["distancia_m"] > 10 or o["pin_generico"]:
            continue
        truth = set(c["partidas"])
        got = set(o["partidas"].split(" + ")) if o["partidas"] else set()
        cands0 = [set(p.split("+")) for p in o["partidas_candidatas_sin_pin"].split(" | ") if p]
        val.append({"id": o["id"], "direccion": o["direccion"], "superficie_m2": o["superficie_m2"],
                    "estado": o["estado"], "verdad": "+".join(sorted(truth)), "elegida": "+".join(sorted(got)),
                    "resultado_validacion": "igual" if got == truth else ("distinta" if got else "sin_parcela"),
                    "con_frente": bool(o["frente_aviso_m"]), "con_fondo": bool(o["fondo_aviso_m"]),
                    "estado_sin_pin": o["estado_sin_pin"], "candidatas_sin_pin": o["candidatas_sin_pin"],
                    "sin_pin": "unica_y_correcta" if cands0 == [truth] else
                    ("entre_candidatas" if truth in cands0 else ("otra" if cands0 else "ninguna"))})
    _write(dest / "validacion.csv", val)

    # what the parcel changes. Three kinds:
    #   zona_corregida     confirmed parcel in another zone than the one the run used (the 30/150 m rule, or the
    #                      parcel straddles zones): the system was wrong, up or down
    #   ubicacion_distinta the address points to a lot away from the pin, or the pin's parcel is on another street:
    #                      maybe a misplaced pin (what Gonzalo is after); low precision, checked by hand
    #   titulo_otra_zona   the title states a zone and the parcel is in another one
    import yaml
    alias = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))["productos"]["alias_zonas"]
    fot = {r["zona"]: _f(r["fot"]) for r in csv.DictReader(open(ROOT / "data" / "fot_por_zona.csv", encoding="utf-8"))}
    # zone codes as written in a title ("Lote 850 m2 Rm1"); one-letter codes (E) would match any word
    zone_code = re.compile(r"\b(" + "|".join(sorted((re.escape(z) for z in fot if len(z) >= 2 and z[-1].isdigit()),
                                                  key=len, reverse=True)) + r")\b")
    min_s = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))["zonificacion"]["superficie_min_prefiltro"]
    errs = []
    for o in out:
        if o["estado"] not in ("confirmada", "probable_por_direccion", "pin_otra_calle"):
            continue
        zp, zu = o["zona_parcela"], o["zona_usada"]
        f_parcel, f_used, f_pin = fot.get(zp), _f(next((r["fot_usado"] for r in rows if r["id"] == o["id"]), None)), \
            fot.get(o["zona_pin"])
        maps = f"https://www.google.com/maps?q={o['lat_catastro']:.6f},{o['lon_catastro']:.6f}" if o["lat_catastro"] else ""
        base = {**o, "fot_parcela": f_parcel, "fot_usado": f_used, "fot_pin": f_pin, "mapa_parcela": maps}
        if o["estado"] == "confirmada" and zp and zu and zu not in alias.get(zp, [zp]):
            sense = "baja" if (f_parcel or 0) < (f_used or 0) else ("sube" if (f_parcel or 0) > (f_used or 0) else "igual")
            errs.append({**base, "tipo": "zona_corregida", "sentido_fot": sense,
                         "detalle": f"parcela en {o['zonas_parcela']} (la corrida usó {zu}, FOT {f_used} -> {f_parcel})"})
        far = o["dist_pin_m"] is not None and o["dist_pin_m"] > 50
        if (_f(o["superficie_m2"]) or 0) >= min_s and (o["estado"] == "pin_otra_calle" or (
                o["estado"] == "probable_por_direccion" and (far or o["pin_generico"]))):
            # against the FOT the run evaluated the listing with: "sube" = the run may have lost an opportunity
            ref = f_used if f_used is not None else f_pin
            sense = "sube" if (f_parcel or 0) > (ref or 0) else ("baja" if (f_parcel or 0) < (ref or 0) else "igual")
            what = "la parcela del pin no da a la calle del aviso" if o["estado"] == "pin_otra_calle" else \
                ("pin genérico; la dirección apunta a esta parcela" if o["pin_generico"] else
                 f"la dirección apunta a una parcela a {o['dist_pin_m']} m del pin")
            errs.append({**base, "tipo": "ubicacion_distinta", "sentido_fot": sense,
                         "detalle": f"{what}: {o['zonas_parcela'] or 'sin zona'} (FOT {f_parcel}; la corrida usó "
                                    f"{zu or 'sin zona'}, FOT {ref})"})
        said = set(zone_code.findall(o["titulo"] or ""))
        if o["estado"] == "confirmada" and said and zp and not any(zp.startswith(z) for z in said):  # Rma2 = Rma2C
            errs.append({**base, "tipo": "titulo_otra_zona", "sentido_fot": "",
                         "detalle": f"el título dice {', '.join(sorted(said))}; la parcela está en {o['zonas_parcela']}"})
    errs.sort(key=lambda e: (e["tipo"], e["sentido_fot"] != "sube", e["resultado"] == "descartado"))
    _write(dest / "posibles_errores.csv", errs)

    st = Counter(o["estado"] for o in out)
    big = [o for o in out if (_f(o["superficie_m2"]) or 0) >= 800]
    st_big = Counter(o["estado"] for o in big)
    hits = [o for o in out if o["resultado"] in ("oportunidad", "casi", "gran_predio")]
    st_hits = Counter(o["estado"] for o in hits)
    vr = Counter(v["resultado_validacion"] for v in val)
    v0 = Counter(v["sin_pin"] for v in val)
    et = Counter((e["tipo"], e["sentido_fot"]) for e in errs)
    hit_ids = {o["id"] for o in out if o["resultado"] == "oportunidad"}
    lines = [
        f"Corrida: {run.name} | avisos emparejados: {len(out)} | pines genéricos: {sum(o['pin_generico'] for o in out)}",
        "Estado (todos):          " + ", ".join(f"{k} {v}" for k, v in st.most_common()),
        f"Estado (>= 800 m2, {len(big)}): " + ", ".join(f"{k} {v}" for k, v in st_big.most_common()),
        f"Estado (hits/casi/gran predio, {len(hits)}): " + ", ".join(f"{k} {v}" for k, v in st_hits.most_common()),
        f"Ventana por altura (Georef): {sum(o['ventana'] == 'altura' for o in out)} | por calle entera: "
        f"{sum((o['ventana'] or '').startswith('calle') for o in out)}",
        f"Validación contra {len(val)} avisos ya emparejados a <= 10 m del pin: "
        + ", ".join(f"{k} {v}" for k, v in vr.most_common()),
        "  ... solo con la dirección (sin pin): " + ", ".join(f"{k} {v}" for k, v in v0.most_common()),
        f"  ... solo con la dirección, avisos que dicen el frente ({sum(v['con_frente'] for v in val)}): "
        + ", ".join(f"{k} {n}" for k, n in Counter(v["sin_pin"] for v in val if v["con_frente"]).most_common()),
        f"  ... solo con la dirección, avisos sin frente ({sum(not v['con_frente'] for v in val)}): "
        + ", ".join(f"{k} {n}" for k, n in Counter(v["sin_pin"] for v in val if not v["con_frente"]).most_common()),
        f"Correcciones y posibles errores: {len(errs)} | " + ", ".join(f"{t} {s or ''} {n}".replace("  ", " ")
                                                                       for (t, s), n in sorted(et.items())),
        f"  de ellas en hits actuales: {sum(e['id'] in hit_ids for e in errs)}",
    ]
    (dest / "resumen.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def _write(p: Path, rows: list[dict]) -> None:
    with open(p, "w", encoding="utf-8", newline="") as fh:
        if not rows:
            return
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    sys.exit(main())
