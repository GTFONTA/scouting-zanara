"""Plataforma para socios: un mapa liviano por municipio con las oportunidades de la última corrida, y su listado.

Usage:
    python tools/plataforma_socios.py            # arma runs/plataforma/ (index.html + datos/<municipio>.json)
    python tools/plataforma_socios.py --base     # además rehace el plano de fondo (manzanas, localidades, zonas)
    python tools/plataforma_socios.py --parcelas # además rehace la capa de capacidad constructiva (si no, se rehace
                                                 # sola cuando tiene más de 6 días)
    python tools/plataforma_socios.py --copiar "G:/Mi unidad/.../plataforma_socios"   # además copia lo publicable ahí
                                                 # (la tarea semanal "Actualizar plataforma de socios" publica desde esa carpeta)

Sale de la última corrida con resultado.csv de cada municipio; solo los avisos que no se descartaron
(oportunidad, casi, gran predio). La página se publica como Artifact de claude.ai: no puede cargar mosaicos de
mapa ni imágenes satelitales, así que el fondo es vectorial (manzanas del padrón, localidades y zonas del código)
y cada aviso trae links a Google Maps y Street View. El plano de fondo se cachea en runs/plataforma/base/.

Capa de capacidad constructiva (se carga solo si se prende): m² construibles de cada parcela del padrón, con el mismo
cálculo que el "Mapa de oportunidades" de cada corrida (src/mapa.py; CABA: src/mapa_caba.py, envolvente del Código
Urbanístico). En datos/<municipio>_parcelas.txt: el binario comprimido de pack_parcels en base64 (Artifacts no
sirve archivos binarios); el original queda en runs/plataforma/base/<municipio>_parcelas.dat.
"""

from __future__ import annotations

import base64
import csv
import gzip
import json
import pickle
import re
import shutil
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

import pyproj
import shapely
from shapely.geometry import shape
from shapely.ops import transform, unary_union

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "plataforma"
BASE = OUT / "base"
TO_DEG = pyproj.Transformer.from_crs(5347, 4326, always_xy=True).transform
Q = 1e5  # coordinates as integers of 1e-5 degree (~1 m)

MUNIS = [  # orden del selector (de sur a norte)
    {"slug": "caba", "nombre": "CABA", "hash": "caba"},
    {"slug": "vicente_lopez", "nombre": "Vicente López", "hash": "vicente-lopez"},
    {"slug": "san_isidro", "nombre": "San Isidro", "hash": "san-isidro"},
    {"slug": "san_fernando", "nombre": "San Fernando", "hash": "san-fernando"},
    {"slug": "tigre", "nombre": "Tigre", "hash": "tigre"},
]


def latest_run(slug: str) -> Path | None:
    base = ROOT / "runs" if slug == "san_isidro" else ROOT / "runs" / slug
    runs = sorted(p for p in base.iterdir()
                  if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{4}", p.name) and (p / "resultado.csv").exists())
    return runs[-1] if runs else None


def num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x != x:
        return None
    return int(round(x)) if abs(x) >= 100 else round(x, 2)


def first(r: dict, *cols):
    for c in cols:
        v = (r.get(c) or "").strip()
        if v:
            return v
    return ""


# ------------------------------------------------------------------ avisos
def listings(slug: str, run: Path) -> list[dict]:
    caba = slug == "caba"
    out = []
    with open(run / "resultado.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if r.get("resultado") in ("", "descartado"):
                continue
            try:
                lat, lon = float(first(r, "lat_usada", "lat")), float(first(r, "lon_usada", "lon"))
            except ValueError:
                continue
            if lat != lat or lon != lon:
                continue
            otros = [u for u in re.split(r"[\s|;,]+", r.get("otros_links") or "") if u.startswith("http")]
            a = {
                "id": r["id"], "portal": r.get("portal", ""), "url": r.get("url", ""), "otros": otros[:4],
                "tit": (r.get("titulo") or "").strip()[:140], "tipo": r.get("tipologia", ""),
                "res": r["resultado"], "via": r.get("via", ""),
                "prod": first(r, "mejor_producto", "rent_producto"),
                "precio": num(r.get("precio_usd")),
                "sup": num(first(r, "superficie_terreno_m2", "superficie_m2", "superficie_catastro_m2")),
                "frente": num(first(r, "frente_catastro_m", "frente_m")),
                "dir": (r.get("direccion") or "").strip(),
                "loc": first(r, "localidad", "barrio_usado", "barrio"),
                "lat": round(lat, 6), "lon": round(lon, 6), "conf": r.get("flag_confianza", ""),
                "zona": first(r, "distrito_cpu") if caba else first(r, "zona_fot_usado", "zona"),
                "fot": None if caba else num(first(r, "fot_efectivo", "fot_usado")),
                "m2": num(r.get("m2_construibles")),
                "inc": num(first(r, "incidencia_total_usd_m2", "incidencia_usd_m2")),
                "uds": None if caba else num(r.get("unidades_por_derecho")),
                "usdu": None if caba else num(r.get("usd_por_unidad_derecho")),
                "venta": num(r.get("rent_venta_usd_m2")), "margen": num(r.get("rent_margen_pct")),
                "flags": (r.get("flags") or "").strip()[:600], "alertas": (r.get("alertas") or "").strip()[:400],
                "pub": r.get("fecha_publicacion", ""), "n": num(r.get("cantidad_publicaciones")) or 1,
            }
            if caba:
                a.update(alt=num(r.get("altura_max_m")), pisos=r.get("pisos", ""),
                         plusv=num(r.get("plusvalia_usd")), ratio=num(r.get("ratio_incidencia")))
            out.append({k: v for k, v in a.items() if v not in (None, "", [])})
    order = {"oportunidad": 0, "casi": 1, "gran_predio": 2}
    out.sort(key=lambda a: (order.get(a["res"], 9), a.get("inc") or 1e9))
    return out


# ------------------------------------------------------------------ plano de fondo
def enc(geom) -> list:
    """Polygon/MultiPolygon in degrees -> [ring, ...] (all polygons' rings, holes included) as delta-encoded ints."""
    rings = []
    polys = list(geom.geoms) if geom.geom_type in ("MultiPolygon", "GeometryCollection") else [geom]
    for p in polys:
        if p.geom_type != "Polygon" or p.is_empty:
            continue
        for ring in [p.exterior, *p.interiors]:
            pts = [(round(y * Q), round(x * Q)) for x, y in ring.coords[:-1]]
            if len(pts) < 3:
                continue
            flat, py, px = [], 0, 0
            for y, x in pts:
                flat += [y - py, x - px]
                py, px = y, x
            rings.append(flat)
    return rings


def blocks_from(geoms_m: list, simplify_m: float = 1.2, min_area: float = 80) -> list:
    """Parcels (EPSG:5347) -> city blocks: buffered union, shrunk back, simplified, in degrees."""
    t0 = time.time()
    u = shapely.union_all(shapely.buffer(shapely.make_valid(geoms_m), 0.8, quad_segs=1))
    u = u.buffer(-0.8, quad_segs=1).simplify(simplify_m)
    parts = [g for g in getattr(u, "geoms", [u]) if g.geom_type == "Polygon" and g.area >= min_area]
    print(f"  {len(parts)} manzanas ({time.time() - t0:.0f} s)")
    return [enc(transform(TO_DEG, g)) for g in parts]


def zones_layer(geojson: Path, normativa: Path) -> list:
    norm = {r["zona"]: r for r in csv.DictReader(open(normativa, encoding="utf-8"))}
    fc = json.loads(geojson.read_text(encoding="utf-8"))
    by = defaultdict(list)
    for f in fc["features"]:
        if f.get("geometry"):
            by[f["properties"]["zona"]].append(shape(f["geometry"]).buffer(0))
    out = []
    for z, gs in by.items():
        r = norm.get(z, {})
        g = unary_union(gs).simplify(0.00002)
        out.append({"z": z, "fot": num(r.get("fot")), "multi": r.get("multifamiliar", ""), "g": enc(g)})
    return out


def localities_layer(geojson: Path) -> list:
    fc = json.loads(geojson.read_text(encoding="utf-8"))
    out = []
    for f in fc["features"]:
        g = shape(f["geometry"]).buffer(0)
        c = g.representative_point()
        out.append({"n": f["properties"]["barrio"], "c": [round(c.y, 5), round(c.x, 5)], "g": enc(g.simplify(0.00003))})
    return out


def build_base(slug: str) -> dict:
    print(f"plano de fondo de {slug}")
    if slug == "caba":
        with open(ROOT / "data" / "padron_caba" / "parcelas.pkl", "rb") as fh:
            pad = pickle.load(fh)
        geoms = pad["geom"]
        mz = blocks_from(geoms)
        by = defaultdict(list)
        for g, b in zip(geoms, pad["barrio"]):
            by[b.strip().title() if b else ""].append(g)
        loc = []
        for b, gs in by.items():
            if not b:
                continue
            u = shapely.union_all(shapely.buffer(gs, 15, quad_segs=1)).buffer(-15, quad_segs=1).simplify(4)
            u = transform(TO_DEG, u)
            c = u.representative_point()
            loc.append({"n": b, "c": [round(c.y, 5), round(c.x, 5)], "g": enc(u)})
        return {"mz": mz, "loc": loc, "zon": []}
    with gzip.open(ROOT / "data" / "padron" / f"{slug}_parcelas.json.gz", "rt", encoding="utf-8") as fh:
        raw = json.load(fh)
    geoms = [shape(r["geom"] if isinstance(r["geom"], dict) else json.loads(r["geom"].replace("'", '"')))
             for r in raw if r.get("geom")]
    mz = blocks_from(geoms)
    if slug == "san_isidro":
        loc = localities_layer(ROOT / "data" / "barrios_san_isidro.geojson")
        zon = zones_layer(ROOT / "data" / "zonas_san_isidro.geojson", ROOT / "data" / "normativa_zonas.csv")
    else:
        d = ROOT / "municipios" / slug
        loc = localities_layer(d / "localidades.geojson")
        zon = zones_layer(d / "zonas.geojson", d / "normativa_zonas.csv")
    return {"mz": mz, "loc": loc, "zon": zon}


# ------------------------------------------------------------------ capacidad constructiva de cada parcela
PARC_MAX_DAYS = 6       # the layer is rebuilt when older than this (normativa, padrón and Ciudad 3D cache change)
PARC_SIMPLIFY_M = 0.3
QP = 1e6                # parcel coordinates as integers of 1e-6 degree (~0.1 m)


def pack_parcels(geoms_m: list, meta: dict) -> bytes:
    """Parcels (EPSG:5347) + per-parcel columns -> gzip(Uint32 json length, json, pad to 4, Int32 header
    [N parcels, R rings, V vertices, ox, oy, 1], Int32 parcel->first ring [N+1], Int32 ring->first vertex [R+1],
    Int32 coordinates [2V] delta-encoded inside each ring, the first vertex relative to (ox, oy)). Exterior rings only."""
    import numpy as np
    pr, rv, chunks = [0], [0], []
    for g in geoms_m:
        g = g.simplify(PARC_SIMPLIFY_M, preserve_topology=True) if g is not None else None
        polys = [] if g is None or g.is_empty else (list(g.geoms) if g.geom_type == "MultiPolygon" else [g])
        for p in polys:
            if p.geom_type != "Polygon":
                continue
            xy = np.asarray(p.exterior.coords)[:-1]
            if len(xy) >= 3:
                chunks.append(xy)
                rv.append(rv[-1] + len(xy))
        pr.append(len(rv) - 1)
    xy = np.vstack(chunks)
    lon, lat = pyproj.Transformer.from_crs(5347, 4326, always_xy=True).transform(xy[:, 0], xy[:, 1])
    q = np.round(np.column_stack([lon, lat]) * QP).astype(np.int64)
    ox, oy = int(q[:, 0].min()), int(q[:, 1].min())
    q -= (ox, oy)
    d = np.diff(q, axis=0, prepend=[[0, 0]])
    starts = np.asarray(rv[:-1])
    d[starts] = q[starts]                                     # first vertex of each ring: absolute (from the origin)
    head = np.array([len(geoms_m), len(rv) - 1, len(q), ox, oy, 1], dtype="<i4")
    js = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    js += b" " * (-(4 + len(js)) % 4)
    body = (np.array([len(js)], dtype="<u4").tobytes() + js + head.tobytes() + np.asarray(pr, dtype="<i4").tobytes()
            + np.asarray(rv, dtype="<i4").tobytes() + d.astype("<i4").tobytes())
    return gzip.compress(body, compresslevel=9, mtime=0)


def parcels_pba(slug: str) -> bytes:
    """m² construibles of every parcel as in the run's map (src/mapa.py, ParcelM2): calculator per parcel where the
    municipio has it on (parcela.calculadora), else surface × FOT of the zone, prorated by zone."""
    sys.path.insert(0, str(ROOT))
    from src import mapa
    from src.config import load_config, path
    from src.locate import load_normativa
    from src.padron import Padron
    cfg = load_config(None if slug == "san_isidro" else slug)
    z, c = cfg["zonificacion"], cfg["parcela"]
    padron = Padron(c["padron"], path(z["calles_geojson"]), ROOT, path(z["zonas_geojson"]), c.get("parametros"))
    calc = None
    if c.get("calculadora"):
        if c.get("calculadora_tipo") in ("pba", "tigre"):
            from src.calculadora_pba import CalculadoraPBA
            calc = CalculadoraPBA(padron, cfg)
        else:
            from src.calculadora import Calculadora
            calc = Calculadora(padron, c["padron"])
    m2f = mapa.ParcelM2(padron, calc, load_normativa(cfg), cfg.get("productos") or {})
    cols = {k: [] for k in ("id", "sup", "m2", "mf", "fr", "zi", "hi")}
    zl, hl, errors = {}, {}, 0
    for i, p in enumerate(padron.parcels):
        try:
            info = m2f(i)
        except Exception:                                      # noqa: BLE001 - drawn without m²
            errors += 1
            info = {"m2": None, "mf": "", "zonas": "", "como": "error de la calculadora"}
        cols["id"].append(p["pda"])
        cols["sup"].append(round(p["area"]))
        cols["m2"].append(info["m2"])
        cols["mf"].append({"Sí": 2, "Condicional": 1}.get(info["mf"], 0))
        cols["fr"].append(round(sum(p["frentes"].values()), 1))
        cols["zi"].append(zl.setdefault(info["zonas"], len(zl)))
        cols["hi"].append(hl.setdefault(info["como"], len(hl)))
    print(f"  {len(padron.parcels)} parcelas, {sum(1 for v in cols['m2'] if v)} con vivienda, "
          f"{errors} errores de la calculadora, calculadora {'prendida' if calc else 'apagada (FOT de la zona)'}")
    meta = {"tipo": "pba", "calc": bool(calc), **cols, "zonas": list(zl), "como": list(hl),
            "cortes": {"m2": mapa.m2_breaks(cfg), "fot": mapa.FOT_BREAKS}}
    return pack_parcels([p["g"] for p in padron.parcels], meta)


def parcels_caba() -> bytes:
    """m² construibles of every parcel of the city with the Código Urbanístico envelope, as in src/mapa_caba.py."""
    sys.path.insert(0, str(ROOT))
    from src import mapa_caba as mc
    from src.config import load_config, path
    cfg = load_config("caba")
    k = cfg["caba"]
    pad, cu = mc.load_padron(), mc.load_cu()
    cache = json.loads(path(k["cache"]).read_text(encoding="utf-8"))
    c3d = {s.upper(): v for s, v in cache.get("smp", {}).items() if isinstance(v, dict)}
    cat = {}
    for v in list(cache.get("pin", {}).values()) + list(cache.get("catastro_smp", {}).values()):
        if v and mc._f(v.get("frente")):
            cat[v["smp"].upper()] = mc._f(v["frente"])
    by_block, city_depth = mc.depths(pad, c3d)
    cols = {k2: [] for k2 in ("id", "sup", "m2", "alt", "lim", "plan", "p3d", "fr", "frc", "di")}
    dl = {}
    for i in range(len(pad["smp"])):
        m2, unit_h, limit_h, plan, plan_src, front, front_src, _restr, dist, _inc = mc.parcel_m2(
            i, pad, cu, c3d, cat, k, by_block.get(mc.block(pad["smp"][i]), city_depth))
        for key, v in zip(("id", "sup", "m2", "alt", "lim", "plan", "p3d", "fr", "frc"),
                          (pad["smp"][i], round(float(pad["area"][i])), m2, unit_h and round(unit_h, 1),
                           limit_h and round(limit_h, 1), plan, plan_src, front, front_src)):
            cols[key].append(v)
        cols["di"].append(dl.setdefault(dist, len(dl)))
    print(f"  {len(pad['smp'])} parcelas, {sum(1 for v in cols['m2'] if v)} con m², Ciudad 3D en caché: {len(c3d)}")
    meta = {"tipo": "caba", **cols, "distritos": list(dl),
            "cortes": {"m2": mc.m2_breaks(cfg), "fot": [1, 2, 3, 4, 5, 6], "alt": [10, 13, 16, 20, 27, 35]},
            "etiquetas_alt": ["< 10", "10", "13", "16", "20", "27", "≥ 35"]}
    return pack_parcels(pad["geom"], meta)


def parcels_file(slug: str, force: bool) -> Path | None:
    """Cached runs/plataforma/base/<slug>_parcelas.dat, rebuilt with --parcelas or when older than PARC_MAX_DAYS.
    If the rebuild fails the old file is kept (and the platform goes on without the layer if there is none)."""
    f = BASE / f"{slug}_parcelas.dat"
    if not force and f.exists() and time.time() - f.stat().st_mtime < PARC_MAX_DAYS * 86400:
        return f
    print(f"capacidad constructiva de {slug}")
    t0 = time.time()
    try:
        blob = parcels_caba() if slug == "caba" else parcels_pba(slug)
    except Exception as e:                                     # noqa: BLE001
        print(f"  ERROR: {e!r}" + (" (queda la versión anterior)" if f.exists() else " (sin capa de parcelas)"))
        return f if f.exists() else None
    f.write_bytes(blob)
    print(f"  {len(blob) / 1e6:.1f} MB ({time.time() - t0:.0f} s)")
    return f


# ------------------------------------------------------------------ main
def main() -> None:
    rebuild = "--base" in sys.argv
    (OUT / "datos").mkdir(parents=True, exist_ok=True)
    BASE.mkdir(parents=True, exist_ok=True)
    manifest = []
    for m in MUNIS:
        slug = m["slug"]
        run = latest_run(slug)
        if run is None:
            print(f"{slug}: sin corridas, se omite")
            continue
        bf = BASE / f"{slug}.json"
        if rebuild or not bf.exists():
            bf.write_text(json.dumps(build_base(slug), separators=(",", ":")), encoding="utf-8")
        base = json.loads(bf.read_text(encoding="utf-8"))
        avs = listings(slug, run)
        counts = {k: sum(a["res"] == k for a in avs) for k in ("oportunidad", "casi", "gran_predio")}
        corrida = f"{run.name[8:10]}/{run.name[5:7]}/{run.name[:4]}"
        data = {"slug": slug, "corrida": corrida, "avisos": avs, **base}
        f = OUT / "datos" / f"{slug}.json"
        f.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        pf = parcels_file(slug, "--parcelas" in sys.argv)
        pt = OUT / "datos" / f"{slug}_parcelas.txt"      # base64: Artifacts only serves text, image and media types
        if pf:
            pt.write_bytes(base64.b64encode(pf.read_bytes()))
        manifest.append({**m, "corrida": corrida, "counts": counts, "kb": round(f.stat().st_size / 1024),
                         "parc_kb": round(pt.stat().st_size / 1024) if pf else 0})
        print(f"{slug}: corrida {run.name}, {len(avs)} avisos {counts}, {f.stat().st_size / 1e6:.1f} MB")
    tpl = (ROOT / "tools" / "plataforma_socios.html").read_text(encoding="utf-8")
    hoy = date.today().strftime("%d/%m/%Y")
    html = tpl.replace("__MANIFEST__", json.dumps(manifest, ensure_ascii=False)).replace("__HOY__", hoy)
    (OUT / "index.html").write_text(html, encoding="utf-8")
    print(f"-> {OUT / 'index.html'}")
    if "--copiar" in sys.argv:
        dest = Path(sys.argv[sys.argv.index("--copiar") + 1])
        (dest / "datos").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OUT / "index.html", dest / "index.html")
        for m in manifest:
            for name in (f"{m['slug']}.json", f"{m['slug']}_parcelas.txt" if m["parc_kb"] else None):
                if name:
                    shutil.copyfile(OUT / "datos" / name, dest / "datos" / name)
        print(f"copia -> {dest} ({len(manifest)} municipios)")
    if len(manifest) < len(MUNIS):
        sys.exit(f"faltan municipios: solo {len(manifest)} de {len(MUNIS)}")


if __name__ == "__main__":
    main()
