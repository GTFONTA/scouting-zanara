"""Mapa de oportunidades de CABA: imagen satelital + parcelas del catastro de la Ciudad + avisos de una corrida.

El mismo mapa que el de San Isidro (src/mapa.py), con los datos del motor de CABA (src/motor_caba.py):
  - avisos evaluados de la corrida: el polígono de su parcela (SMP, o las parcelas emparejadas) si la parcela coincide
    con el aviso; si no, un círculo en el pin. Color según el ranking elegido (incidencia ÷ referencia Ley 6062,
    venta − costo, incidencia con plusvalía, m² construibles...), filtro por tipología y casillas por resultado
  - capa que se prende y apaga: m² construibles de TODAS las parcelas de la Ciudad con la envolvente del Código
    Urbanístico (motor_caba.envelope). Unidad de edificabilidad y plano límite del CSV del Código Urbanístico; planta
    edificable de Ciudad 3D donde ya se consultó (caché), si no frente × fondo edificable de la manzana (calibrado con las
    parcelas de la misma manzana ya consultadas en Ciudad 3D); frente del catastro de
    Ciudad 3D o, si no, estimado con el contorno de la manzana. Es una estimación para mirar el mapa: los m² de
    cada aviso son los de la corrida
  - contorno de parcelas, nombres de calles, fondo satélite o calles

Fuentes (datos abiertos de la Ciudad, data.buenosaires.gob.ar, bajadas el 01/12/2026 a data/fuentes/caba/):
  parcelas_catastrales.zip (318.046 parcelas, 07/07/2026) y codigo-urbanistico.csv (14/05/2025).
Las parcelas preparadas (geometría, superficie, frente estimado) se guardan en data/padron_caba/parcelas.pkl; se
rehacen solas si el zip es más nuevo (tarda ~4 min).

A mano: python tools/mapa_oportunidades.py --municipio caba [runs/caba/<corrida>]
Salida: runs/caba/<corrida>/Mapa de oportunidades - CABA.html
"""

from __future__ import annotations

import csv
import json
import pickle
import re
import time
from pathlib import Path

import numpy as np

from .config import ROOT, path
from .mapa import Q, SIMPLIFY_M, TO_DEG, _f, encode
from .motor_caba import SPECIAL, envelope

SRC_PARCELAS = "data/fuentes/caba/parcelas_catastrales.zip"
SRC_CU = "data/fuentes/caba/codigo-urbanistico.csv"
PADRON = "data/padron_caba/parcelas.pkl"
FRONT_BIAS_M = 1.0     # the estimated front takes 0,5 m of each side wall: 12.603 parcels vs the catastro, median +1,0 m


def norm_smp(s: str) -> str:
    return re.sub(r"\s+", "", s or "").upper()


def latest_run() -> Path | None:
    base = ROOT / "runs" / "caba"
    runs = sorted(p for p in base.iterdir()
                  if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{4}", p.name) and (p / "resultado.csv").exists())
    return runs[-1] if runs else None


# ------------------------------------------------------------------ parcels of the city
def load_padron(rebuild: bool = False) -> dict:
    """{'smp', 'barrio', 'area', 'frente', 'geom'} (geometry in EPSG:5347), cached in data/padron_caba/."""
    pkl, src = path(PADRON), path(SRC_PARCELAS)
    if not src.exists():
        raise FileNotFoundError(f"falta {SRC_PARCELAS} (datos abiertos de la Ciudad, dataset 'parcelas')")
    if pkl.exists() and not rebuild and pkl.stat().st_mtime >= src.stat().st_mtime:
        with open(pkl, "rb") as fh:
            return pickle.load(fh)
    import geopandas as gpd
    import shapely
    t0 = time.time()
    g = gpd.read_file(f"zip://{src}", engine="pyogrio").to_crs(5347)
    g["smp"] = g["smp"].map(norm_smp)
    g["mz"] = g["seccion"] + "-" + g["manzana"]
    # front = parcel boundary on the block's outline (a corner or a through lot adds both streets)
    blocks = g.dissolve("mz").geometry.buffer(0.3).buffer(-0.3).boundary
    outline = shapely.buffer(blocks.reindex(g["mz"]).values, 0.5)
    front = shapely.length(shapely.intersection(g.geometry.boundary.values, outline))
    out = {"smp": g["smp"].tolist(), "barrio": g["barrio"].fillna("").tolist(),
           "area": g.geometry.area.to_numpy(), "frente": np.maximum(0.0, front - FRONT_BIAS_M),
           "geom": list(g.geometry.values)}
    pkl.parent.mkdir(parents=True, exist_ok=True)
    with open(pkl, "wb") as fh:
        pickle.dump(out, fh, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"padrón de CABA preparado: {len(out['smp'])} parcelas ({time.time() - t0:.0f} s)")
    return out


def load_cu() -> dict:
    """SMP -> row of the Código Urbanístico CSV."""
    with open(path(SRC_CU), encoding="utf-8") as fh:
        return {norm_smp(r["smp"]): r for r in csv.DictReader(fh)}


def block(smp: str) -> str:
    return "-".join(smp.split("-")[:2])


def depths(pad: dict, c3d: dict) -> tuple[dict, float]:
    """Buildable depth (L.O. to L.F.I.) of each block, from the parcels already queried in Ciudad 3D: median of their
    footprint ÷ estimated front, where the band limits the footprint. Checked on 2.349 listings of the 27/11 run
    (each one left out of its own block): median 1,00 of the run's m², 62% within ±20%; with the fixed 21,65 m it
    was 0,88 and 51%. Blocks with no sample use the city's median (25,7 m on 01/12/2026)."""
    by_smp = {s: i for i, s in enumerate(pad["smp"])}
    samples: dict[str, list] = {}
    for smp, e in c3d.items():
        i = by_smp.get(smp)
        plan = _f(e.get("sup_edificable_planta"))
        if i is None or not plan:
            continue
        front, area = float(pad["frente"][i]), float(pad["area"][i])
        if front > 3 and plan < 0.97 * area:
            samples.setdefault(block(smp), []).append(plan / front)
    city = float(np.median([d for v in samples.values() for d in v])) if samples else 21.65
    return {b: float(np.median(v)) for b, v in samples.items()}, city


def parcel_m2(i: int, pad: dict, cu: dict, c3d: dict, cat: dict, k: dict, depth: float) -> list:
    """[m2, unit height, plano límite, planta, planta de Ciudad 3D?, frente, frente del catastro?, restringida?,
    distrito, incidencia UVA] of parcel i, with motor_caba.envelope. Without Ciudad 3D the footprint is
    front × the block's buildable depth (depths())."""
    smp, s = pad["smp"][i], float(pad["area"][i])
    row, e = cu.get(smp) or {}, c3d.get(smp)
    if e:
        unit_h = max((_f(x) or 0 for x in (e.get("unidad_edificabilidad") or e.get("altura_max") or [0])), default=0.0)
        limit_h = _f(e.get("altura_max_plano_limite")) or 0.0
    else:
        unit_h = max((_f(row.get(f"uni_edif_{j}")) or 0 for j in range(1, 5)), default=0.0)
        limit_h = _f(row.get("plano_l")) or 0.0
    front_cat = cat.get(smp)
    front = front_cat or float(pad["frente"][i]) or None
    plan_c3d, sup_cat = (_f(e.get("sup_edificable_planta")), _f(e.get("superficie_parcela"))) if e else (None, None)
    if plan_c3d:
        plan, plan_src = s * min(plan_c3d / (sup_cat or s), 1.0), 1
    elif front:
        plan, plan_src = min(s, front * max(k["banda_minima_m"], depth)), 0
    else:
        plan, plan_src = s, 0
    m2 = envelope(s, plan, unit_h, limit_h, front, k)["m2"] if (unit_h or limit_h) else 0.0
    dist = row.get("dist_cpu_1") or ((e.get("plusvalia") or {}).get("distrito_cpu") if e else "") or ""
    special = bool(SPECIAL.match(dist)) or (row.get("dist_1_grp") or "") in ("APH", "U", "RUA", "UP", "AE", "EE",
                                                                              "Espacio Publico")
    restricted = 1 if (row.get("catalogado") or "0") not in ("0", "") else (2 if special else 0)
    return [round(m2) if m2 else None, unit_h or None, limit_h or None, round(plan), plan_src,
            round(front, 1) if front else None, 1 if front_cat else 0, restricted, dist,
            _f(row.get("inc_uva_21"))]


def m2_breaks(cfg: dict) -> list[float]:
    m = float(cfg["caba"].get("m2_construibles_min") or 1000)
    return sorted({300.0, 600.0, m, 2000.0, 4000.0, 8000.0})


# ------------------------------------------------------------------ listings
def listing(r: dict) -> dict:
    g = lambda k: (r.get(k) or "").strip()       # noqa: E731
    n = lambda k: _f(r.get(k))                   # noqa: E731
    out = {
        "id": g("id"), "tit": g("titulo"), "url": g("url"), "otros": g("otros_links"), "portal": g("portal"),
        "dir": g("direccion"), "loc": g("barrio"), "tipo": g("tipologia"), "precio": n("precio_usd"),
        "sup": n("superficie_m2"), "sup_cat": n("superficie_catastro_m2"), "frente": n("frente_catastro_m"),
        "smp": g("smp"), "dir_cat": g("direccion_catastro"), "empar": g("emparejamiento"),
        "parc_emp": g("parcelas_emparejadas"), "coincide": g("parcela_coincide") == "True",
        "dist": g("distrito_cpu"), "fot": n("fot_usado"), "alt_u": n("altura_unidad_m"), "alt_max": n("altura_max_m"),
        "pisos": g("pisos"), "plan": n("planta_edificable_m2"), "ef": n("eficiencia_planta"),
        "m2": n("m2_construibles"), "inc": n("incidencia_usd_m2"), "plus": n("plusvalia_usd"),
        "inc_tot": n("incidencia_total_usd_m2"), "inc_ref": n("incidencia_referencia_usd_m2"),
        "ratio": n("ratio_incidencia"), "prot": g("proteccion"), "afect": g("afectaciones"),
        "gran": g("gran_predio") == "True", "pot": g("potencial_extra"),
        "r_dif": n("rent_diferencia_usd_m2"), "r_mar": n("rent_margen_pct"), "r_venta": n("rent_venta_usd_m2"),
        "r_costo": n("rent_costo_total_usd_m2"), "r_vf": g("rent_venta_fuente"),
        "res": g("resultado"), "via": g("via"), "motivo": g("motivo_descarte"), "flags": g("flags"),
        "alertas": g("alertas"), "conf": g("flag_confianza"), "pubs": n("cantidad_publicaciones"),
        "fecha": g("fecha_publicacion"), "lat": n("lat_usada"), "lon": n("lon_usada"),
    }
    return {k: v for k, v in out.items() if v not in ("", None, False)}


def build(run: Path, cfg: dict) -> Path:
    """Writes run/Mapa de oportunidades - CABA.html from run/resultado.csv and the city's parcels."""
    t0 = time.time()
    k = cfg["caba"]
    pad = load_padron()
    cu = load_cu()
    cache = json.loads(path(k["cache"]).read_text(encoding="utf-8"))
    c3d = {s.upper(): v for s, v in cache.get("smp", {}).items() if isinstance(v, dict)}
    cat = {}
    for v in list(cache.get("pin", {}).values()) + list(cache.get("catastro_smp", {}).values()):
        if v and _f(v.get("frente")):
            cat[v["smp"].upper()] = _f(v["frente"])
    by_block, city_depth = depths(pad, c3d)
    print(f"parcelas: {len(pad['smp'])} · Código Urbanístico: {len(cu)} · Ciudad 3D en caché: {len(c3d)} "
          f"({time.time() - t0:.0f} s)")

    lon0, lat0 = TO_DEG.transform(*pad["geom"][0].centroid.coords[0])
    ox, oy = int(round(lon0 * Q)), int(round(lat0 * Q))
    geoms, props, dists = [], [], {}
    for i, geom in enumerate(pad["geom"]):
        m2, unit_h, limit_h, plan, plan_src, front, front_src, restr, dist, inc = parcel_m2(
            i, pad, cu, c3d, cat, k, by_block.get(block(pad["smp"][i]), city_depth))
        geoms.append(encode(geom.simplify(SIMPLIFY_M, preserve_topology=True), ox, oy))
        props.append([pad["smp"][i], round(float(pad["area"][i])), m2, unit_h, limit_h, plan, plan_src, front,
                      front_src, restr, dists.setdefault(dist, len(dists)), inc, pad["barrio"][i]])
    print(f"m² construibles: {sum(1 for p in props if p[2])} parcelas con m² ({time.time() - t0:.0f} s)")

    by_smp = {s: i for i, s in enumerate(pad["smp"])}
    with open(run / "resultado.csv", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    items, poly_n = [], 0
    for r in rows:
        if not r.get("lat_usada") or not (r.get("m2_construibles") or r.get("resultado") != "descartado"):
            continue
        it = listing(r)
        smps = [norm_smp(x) for x in (r.get("parcelas_emparejadas") or "").split("+") if x.strip()]
        if not smps and r.get("parcela_coincide") == "True":
            smps = [norm_smp(r.get("smp"))]
        idx = sorted({by_smp[s] for s in smps if s in by_smp})
        if idx:
            it["parc"] = idx
            poly_n += 1
        items.append(it)
    print(f"avisos en el mapa: {len(items)} ({poly_n} con su parcela, {len(items) - poly_n} como punto)")

    data = {
        "municipio": cfg["municipio"]["nombre"], "corrida": run.name, "origen": [ox, oy],
        "parcelas": {"g": geoms, "p": props, "distritos": list(dists),
                     "cortes": {"m2": m2_breaks(cfg), "fot": [1, 2, 3, 4, 5, 6], "alt": [10, 13, 16, 20, 27, 35]},
                     "etiquetas_alt": ["9", "12", "14,6", "17,2", "22,8", "31,2", "38"]},
        "avisos": items,
        "ref": {"ratio_oportunidad": k["ratio_oportunidad"], "ratio_casi": k["ratio_casi"],
                "m2_min": k["m2_construibles_min"], "gran": k["sup_min_gran_predio"]},
    }
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.replace("__TITLE__", f"Mapa de oportunidades - CABA - corrida {run.name}").replace("__DATA__", blob)
    out = run / "Mapa de oportunidades - CABA.html"
    out.write_text(html, encoding="utf-8")
    print(f"mapa -> {out} ({out.stat().st_size / 1e6:.1f} MB, {time.time() - t0:.0f} s)")
    return out


TEMPLATE = r"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="stylesheet" href="https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css">
<script src="https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js"></script>
<style>
  :root { --ink:#1d1d1b; --ink2:#5b5b57; --muted:#8a8a85; --line:#e3e2de; --bg:#ffffff; --accent:#2a78d6; }
  html, body { margin:0; height:100%; font:13px/1.4 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color:var(--ink); }
  #map { position:absolute; inset:0; }
  #panel { position:absolute; top:10px; left:10px; width:310px; max-height:calc(100% - 20px); overflow:auto;
           background:var(--bg); border-radius:10px; box-shadow:0 2px 12px rgba(0,0,0,.25); padding:12px 14px; z-index:2; }
  #panel h1 { font-size:15px; margin:0 0 2px; }
  #panel .sub { color:var(--ink2); font-size:12px; margin-bottom:10px; }
  #panel label.f { display:block; font-size:11px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:10px 0 3px; }
  #panel select { width:100%; padding:5px 6px; font:inherit; border:1px solid var(--line); border-radius:6px; background:#fff; }
  .chk { display:flex; flex-wrap:wrap; gap:4px 12px; }
  .chk label, .tog label { display:flex; align-items:center; gap:5px; cursor:pointer; }
  .tog { display:flex; flex-direction:column; gap:4px; }
  .sec { border-top:1px solid var(--line); margin-top:12px; padding-top:8px; }
  .legend { display:flex; height:12px; border-radius:3px; overflow:hidden; margin-top:6px; }
  .legend span { flex:1; }
  .legend-lab { display:flex; justify-content:space-between; font-size:11px; color:var(--ink2); margin-top:2px; }
  .legend-lab.ticks span { flex:1; text-align:center; font-variant-numeric:tabular-nums; }
  .legend-note { font-size:11px; color:var(--muted); margin-top:3px; }
  .count { font-size:12px; color:var(--ink2); margin-top:8px; }
  #top { margin:4px 0 0; padding:0; list-style:none; }
  #top li { display:flex; gap:6px; align-items:baseline; padding:3px 4px; border-radius:5px; cursor:pointer; }
  #top li:hover { background:#f2f1ee; }
  #top .sw { width:10px; height:10px; border-radius:2px; flex:none; position:relative; top:1px; }
  #top .t { flex:1; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
  #top .v { color:var(--ink2); font-variant-numeric:tabular-nums; }
  #loading { position:absolute; top:50%; left:50%; transform:translate(-50%,-50%); background:#fff; padding:10px 16px;
             border-radius:8px; box-shadow:0 2px 12px rgba(0,0,0,.25); z-index:3; color:var(--ink2); }
  .maplibregl-popup-content { padding:10px 12px; max-width:380px; font:12.5px/1.4 system-ui, sans-serif; }
  .pop h3 { font-size:13.5px; margin:0 0 4px; }
  .pop .meta { color:var(--ink2); margin-bottom:6px; }
  .pop table { border-collapse:collapse; width:100%; }
  .pop td { padding:1px 0; vertical-align:top; }
  .pop td:first-child { color:var(--ink2); padding-right:8px; white-space:nowrap; }
  .pop td:last-child { font-variant-numeric:tabular-nums; }
  .pop .badge { display:inline-block; padding:0 6px; border-radius:9px; font-size:11px; font-weight:600; background:#eee; }
  .pop .badge.oportunidad { background:#d9f0d9; color:#0b5d0b; }
  .pop .badge.casi { background:#fdeccc; color:#7a5000; }
  .pop .badge.gran_predio { background:#dce9fa; color:#174a8a; }
  .pop .long { color:var(--ink2); font-size:11.5px; margin-top:5px; max-height:120px; overflow:auto; }
  .pop a { color:var(--accent); }
  .maplibregl-popup-close-button { font-size:18px; padding:0 6px; }
  @media (max-width:600px) { #panel { width:calc(100% - 48px); max-height:45%; } }
</style>
</head>
<body>
<div id="map"></div>
<div id="loading">Cargando 318.000 parcelas…</div>
<div id="panel">
  <h1>Oportunidades · <span id="muni"></span></h1>
  <div class="sub">Corrida <span id="run"></span> · clic en un lote para ver el detalle</div>

  <label class="f" for="metric">Ranking (color de los avisos)</label>
  <select id="metric"></select>
  <label class="f" for="tipo">Tipología</label>
  <select id="tipo"></select>
  <label class="f">Resultado</label>
  <div class="chk" id="results"></div>
  <div class="chk" style="margin-top:4px"><label><input type="checkbox" id="t-nodata" checked> Mostrar avisos sin dato para este ranking (gris)</label></div>
  <div class="legend" id="leg"></div>
  <div class="legend-lab"><span id="leg-a"></span><span id="leg-b"></span></div>
  <div class="legend-note" id="leg-note"></div>
  <div class="count" id="count"></div>
  <ul id="top"></ul>

  <div class="sec">
    <label class="f">Capas</label>
    <div class="tog">
      <label><input type="checkbox" id="t-parcm2"> m² construibles de todas las parcelas</label>
      <div id="parc-opts" style="display:none; margin-left:22px">
        <select id="parc-metric" style="margin:3px 0">
          <option value="m2">m² construibles (envolvente)</option>
          <option value="fot">m² construibles ÷ superficie</option>
          <option value="alt">Altura de la unidad de edificabilidad</option>
        </select>
        <label><input type="checkbox" id="t-onlyfree"> ocultar catalogadas y distritos especiales</label>
        <div class="legend-lab" style="justify-content:flex-start;gap:4px"><span id="leg2-a"></span></div>
        <div class="legend" id="leg2" style="margin-top:2px"></div>
        <div class="legend-lab ticks" id="leg2-ticks"></div>
        <div class="legend-note">Gris: sin dato de altura en el Código Urbanístico (distritos APH, U, RUA, UP y otros con reglas propias). No quiere decir que no se pueda construir: ver Ciudad 3D. Estimación con la envolvente del CU: planta de Ciudad 3D donde ya se consultó; si no, frente × fondo edificable de la manzana (calibrado con Ciudad 3D). Sin Ciudad 3D, 6 de cada 10 caen a ±20% de lo que daría la corrida. Los m² de cada aviso son los de la corrida.</div>
      </div>
      <label><input type="checkbox" id="t-outline" checked> Contorno de parcelas</label>
      <label><input type="checkbox" id="t-labels" checked> Nombres de calles</label>
      <label><input type="checkbox" id="t-sat" checked> Satélite (si no, plano de calles)</label>
    </div>
  </div>
</div>
<script>
const DATA = __DATA__;
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt = (v, d=0) => v == null ? "—" : Number(v).toLocaleString("es-AR", {maximumFractionDigits:d, minimumFractionDigits:0});
const usd = v => v == null ? "—" : "USD " + fmt(v);
$("muni").textContent = DATA.municipio; $("run").textContent = DATA.corrida;

// ---------- parcel geometry (delta-encoded integers of 1e-6 degree)
const [OX, OY] = DATA.origen;
function ringsOf(i) {
  return DATA.parcelas.g[i].map(poly => poly.map(r => {
    const out = []; let x = OX, y = OY;
    for (let k = 0; k < r.length; k += 2) { x += r[k]; y += r[k+1]; out.push([x/1e6, y/1e6]); }
    out.push(out[0]); return out;
  }));
}
// [smp, superficie, m2, altura unidad, plano límite, planta, planta C3D?, frente, frente catastro?, restringida (1 catalogada, 2 distrito especial), distrito idx, incidencia UVA, barrio]
const P = DATA.parcelas.p;
let parcelFC = null;
function buildParcels() {
  parcelFC = {type:"FeatureCollection", features: P.map((p, i) => ({type:"Feature", id:i,
    properties:{i, m2:p[2] ?? -1, fot: p[2] && p[1] ? p[2]/p[1] : -1, alt:p[3] ?? -1, r:p[9]},
    geometry:{type:"MultiPolygon", coordinates: ringsOf(i)}}))};
}

// ---------- metrics
const R = DATA.ref;
const METRICS = [
  {id:"ratio", name:"Incidencia ÷ referencia Ley 6062", better:"low", unit:"×", get:a => a.ratio ?? null,
   note:`Incidencia con plusvalía ÷ incidencia de referencia del distrito (Ley 6062). Oportunidad ≤ ${fmt(R.ratio_oportunidad,1)}, casi ≤ ${fmt(R.ratio_casi,1)}.`},
  {id:"r_dif", name:"Venta − costo total (USD/m² vendible)", better:"high", unit:"USD/m²", get:a => a.r_dif ?? null,
   note:"Rentabilidad esperada por m²: venta de un departamento a estrenar del barrio − (incidencia + obra). Solo oportunidades, casi y grandes predios."},
  {id:"r_mar", name:"Margen sobre costo (%)", better:"high", unit:"%", get:a => a.r_mar ?? null, note:"(Venta − costo total) ÷ costo total."},
  {id:"inc_tot", name:"Incidencia con plusvalía (USD/m²)", better:"low", unit:"USD/m²", get:a => a.inc_tot ?? a.inc ?? null,
   note:"(Precio + plusvalía de la Ley 6062) ÷ m² construibles de la envolvente."},
  {id:"m2", name:"m² construibles", better:"high", unit:"m²", get:a => a.m2 ?? null, note:"Envolvente del Código Urbanístico (Ciudad 3D)."},
  {id:"precio", name:"Precio", better:"low", unit:"USD", get:a => a.precio ?? null, note:"Más oscuro = más barato."},
  {id:"sup", name:"Superficie del lote", better:"high", unit:"m²", get:a => a.sup ?? null, note:""},
];
const RESULTS = [["oportunidad","Oportunidad"],["casi","Casi"],["gran_predio","Gran predio"],["descartado","Descartado"]];
const BLUE = ["#b7d3f6","#86b6ef","#5598e7","#2a78d6","#1c5cab","#104281","#0a2a52"];
const ORANGE = ["#fde3d3","#f9bf9c","#f39566","#eb6834","#c94f1f","#9a3a14","#6b270b"];
const NODATA = "#a3a39e";

for (const m of METRICS) $("metric").add(new Option(m.name, m.id));
const TIPOS = [...new Set(DATA.avisos.map(a => a.tipo).filter(Boolean))].sort();
$("tipo").add(new Option("Todas", "todas"));
for (const t of TIPOS) $("tipo").add(new Option(t[0].toUpperCase() + t.slice(1), t));
for (const [v, t] of RESULTS) $("results").insertAdjacentHTML("beforeend",
  `<label><input type="checkbox" value="${v}" checked> ${t}</label>`);

// ---------- map
const HAD_HASH = /^#\d/.test(location.hash);
const map = new maplibregl.Map({
  container: "map", maxZoom: 21, hash: true,
  ...(HAD_HASH ? {} : {bounds: bounds(), fitBoundsOptions: {padding: {top:40, bottom:40, left:340, right:40}}}),
  style: {version: 8, sources: {
      sat: {type:"raster", tileSize:256, maxzoom:19, attribution:"Imagen © Esri, Maxar, Earthstar Geographics",
            tiles:["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"]},
      osm: {type:"raster", tileSize:256, maxzoom:19, attribution:"© OpenStreetMap",
            tiles:["https://tile.openstreetmap.org/{z}/{x}/{y}.png"]},
      lab: {type:"raster", tileSize:256, maxzoom:19,
            tiles:["https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}"]}},
    layers: [{id:"osm", type:"raster", source:"osm", layout:{visibility:"none"}},
             {id:"sat", type:"raster", source:"sat"}]},
});
map.addControl(new maplibregl.NavigationControl({visualizePitch:false}), "top-right");
map.addControl(new maplibregl.ScaleControl({unit:"metric"}), "bottom-right");

function bounds() {
  const b = new maplibregl.LngLatBounds();
  for (const a of DATA.avisos) if (a.lon) b.extend([a.lon, a.lat]);
  return b;
}

map.on("load", () => {
  if (!HAD_HASH) map.fitBounds(bounds(), {padding:{top:40, bottom:40, left:340, right:40}, duration:0});
  buildParcels();
  map.addSource("parcelas", {type:"geojson", data: parcelFC, tolerance: 0.3, buffer: 32});
  map.addSource("avisos", {type:"geojson", data: {type:"FeatureCollection", features:[]}});
  map.addSource("pines", {type:"geojson", data: {type:"FeatureCollection", features:[]}});
  map.addLayer({id:"parc-fill", type:"fill", source:"parcelas", minzoom:14, paint:{"fill-color":"#000", "fill-opacity":0}});
  map.addLayer({id:"parc-m2", type:"fill", source:"parcelas", layout:{visibility:"none"},
                paint:{"fill-color":"#000", "fill-opacity":0.62}});
  map.addLayer({id:"parc-line", type:"line", source:"parcelas", minzoom:15,
                paint:{"line-color":"#ffffff", "line-width":["interpolate",["linear"],["zoom"],15,0.3,18,0.9], "line-opacity":0.55}});
  map.addLayer({id:"lab", type:"raster", source:"lab", paint:{"raster-opacity":0.85}});
  map.addLayer({id:"av-fill", type:"fill", source:"avisos", paint:{"fill-color":["get","c"], "fill-opacity":0.85}});
  map.addLayer({id:"av-line", type:"line", source:"avisos",
                paint:{"line-color":"#ffffff", "line-width":["interpolate",["linear"],["zoom"],12,1,17,2.2]}});
  map.addLayer({id:"av-sel", type:"line", source:"avisos", filter:["==",["get","k"],-1],
                paint:{"line-color":"#ffd84d", "line-width":4}});
  map.addLayer({id:"pin", type:"circle", source:"pines",
                paint:{"circle-color":["get","c"], "circle-radius":["interpolate",["linear"],["zoom"],11,4,16,8],
                       "circle-stroke-color":"#ffffff", "circle-stroke-width":2}});
  map.addLayer({id:"pin-sel", type:"circle", source:"pines", filter:["==",["get","k"],-1],
                paint:{"circle-color":"rgba(0,0,0,0)", "circle-radius":12, "circle-stroke-color":"#ffd84d", "circle-stroke-width":3}});
  styleParcels();
  refresh();
  map.once("idle", () => $("loading").remove());
});

// ---------- listings: filter, color, legend, top list
function rankColors(vals, better) {
  const sorted = [...vals].sort((a, b) => a - b), n = sorted.length;
  const cls = v => { if (n < 2) return 6; let lo = 0, hi = n; while (lo < hi) { const m = (lo+hi)>>1; if (sorted[m] < v) lo = m+1; else hi = m; }
                     const q = Math.min(6, Math.floor(lo / n * 7)); return better === "high" ? q : 6 - q; };
  return {cls, sorted};
}
function refresh() {
  const m = METRICS.find(x => x.id === $("metric").value), tipo = $("tipo").value;
  const res = new Set([...$("results").querySelectorAll("input:checked")].map(x => x.value));
  const vis = DATA.avisos.map((a, k) => ({a, k, v: m.get(a)}))
                .filter(o => (tipo === "todas" || o.a.tipo === tipo) && res.has(o.a.res) && (o.v != null || $("t-nodata").checked));
  const withV = vis.filter(o => o.v != null);
  const {cls, sorted} = rankColors(withV.map(o => o.v), m.better);
  const polys = [], pins = [];
  for (const o of vis) {
    o.c = o.v == null ? NODATA : BLUE[cls(o.v)];
    const props = {k:o.k, c:o.c, nd: o.v == null ? 1 : 0};
    if (o.a.parc) polys.push({type:"Feature", properties:props,
        geometry:{type:"MultiPolygon", coordinates:o.a.parc.flatMap(i => ringsOf(i))}});
    else pins.push({type:"Feature", properties:props, geometry:{type:"Point", coordinates:[o.a.lon, o.a.lat]}});
  }
  const ord = f => f.properties.nd ? 0 : 1;
  polys.sort((x, y) => ord(x) - ord(y)); pins.sort((x, y) => ord(x) - ord(y));
  map.getSource("avisos").setData({type:"FeatureCollection", features:polys});
  map.getSource("pines").setData({type:"FeatureCollection", features:pins});
  $("leg").innerHTML = BLUE.map(c => `<span style="background:${c}"></span>`).join("");
  const fv = v => m.unit === "USD" ? usd(v) : m.unit === "×" ? fmt(v, 2) : m.unit === "%" ? fmt(v) + " %" : fmt(v) + " " + m.unit;
  if (sorted.length) {
    const worst = m.better === "high" ? sorted[0] : sorted[sorted.length-1], best = m.better === "high" ? sorted[sorted.length-1] : sorted[0];
    $("leg-a").textContent = "peor " + fv(worst); $("leg-b").textContent = "mejor " + fv(best);
  } else { $("leg-a").textContent = ""; $("leg-b").textContent = ""; }
  $("leg-note").innerHTML = esc(m.note) + ` Colores por séptimos de los avisos visibles. <span style="color:${NODATA}">■</span> sin dato. Polígono = parcela del catastro que coincide con el aviso; círculo = parcela sin confirmar (pin del aviso).`;
  $("count").textContent = `${vis.length} avisos visibles · ${withV.length} con dato · ${polys.length} con parcela`;
  const top = withV.sort((x, y) => m.better === "high" ? y.v - x.v : x.v - y.v).slice(0, 15);
  $("top").innerHTML = top.map((o, j) => `<li data-k="${o.k}"><span class="sw" style="background:${o.c}"></span>
      <span class="t">${j+1}. ${esc(o.a.dir || o.a.tit)}${o.a.loc ? " · " + esc(o.a.loc) : ""}</span><span class="v">${esc(fv(o.v))}</span></li>`).join("");
}
$("top").addEventListener("click", e => {
  const li = e.target.closest("li"); if (!li) return;
  const a = DATA.avisos[+li.dataset.k];
  map.flyTo({center:[a.lon, a.lat], zoom:Math.max(map.getZoom(), 18)});
  openListing(+li.dataset.k, [a.lon, a.lat]);
});
["metric", "tipo", "t-nodata"].forEach(id => $(id).addEventListener("change", refresh));
$("results").addEventListener("change", refresh);

// ---------- parcel layer
function stepColors(breaks) { return [ORANGE[0], ...breaks.map((b, j) => ORANGE[Math.round((j+1) * (ORANGE.length-1) / breaks.length)])]; }
function styleParcels() {
  const metric = $("parc-metric").value, breaks = DATA.parcelas.cortes[metric], cols = stepColors(breaks);
  const e = ["step", ["get", metric], cols[0]]; breaks.forEach((b, j) => e.push(b, cols[j+1]));
  map.setPaintProperty("parc-m2", "fill-color", ["case", ["<=", ["get", metric], 0], NODATA, e]);
  map.setFilter("parc-m2", $("t-onlyfree").checked ? ["==", ["get", "r"], 0] : null);
  const f = v => metric === "fot" ? fmt(v, 1) : fmt(v);
  const labs = metric === "alt" ? DATA.parcelas.etiquetas_alt : ["< " + f(breaks[0]), ...breaks.map(b => "≥ " + f(b))];
  $("leg2").innerHTML = cols.map((c, j) => `<span style="background:${c}" title="${labs[j]}"></span>`).join("");
  $("leg2-a").textContent = {m2:"m²:", fot:"m² ÷ superficie:", alt:"altura de la unidad (m):"}[metric];
  $("leg2-ticks").innerHTML = labs.map(l => `<span>${l.replace("≥ ", "")}</span>`).join("");
}
const vis = (id, on) => map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
$("t-parcm2").addEventListener("change", e => { vis("parc-m2", e.target.checked); $("parc-opts").style.display = e.target.checked ? "" : "none"; });
$("parc-metric").addEventListener("change", styleParcels);
$("t-onlyfree").addEventListener("change", styleParcels);
$("t-outline").addEventListener("change", e => vis("parc-line", e.target.checked));
$("t-labels").addEventListener("change", e => vis("lab", e.target.checked));
$("t-sat").addEventListener("change", e => { vis("sat", e.target.checked); vis("osm", !e.target.checked); });

// ---------- popups
const RES_NAME = {oportunidad:"Oportunidad", casi:"Casi", gran_predio:"Gran predio", descartado:"Descartado"};
const row = (k, v) => v == null || v === "" || v === "—" ? "" : `<tr><td>${k}</td><td>${v}</td></tr>`;
const catastroLink = (lat, lon, dir) => `<a href="https://mapa.buenosaires.gob.ar/informacion/?${new URLSearchParams(Object.assign({lat:lat.toFixed(6), lng:lon.toFixed(6), zl:18, modo:"transporte"}, dir ? {dir} : {}))}" target="_blank" rel="noopener">catastro</a>`;
const svLink = (lat, lon) => `<a href="https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${lat},${lon}" target="_blank" rel="noopener">Street View</a>`;
let popup = null;
function select(k) { map.setFilter("av-sel", ["==", ["get","k"], k]); map.setFilter("pin-sel", ["==", ["get","k"], k]); }
function openListing(k, lngLat) {
  const a = DATA.avisos[k];
  const links = [a.url, ...(a.otros || "").split(/\s+/).filter(Boolean)].map((u, j) =>
    `<a href="${esc(u)}" target="_blank" rel="noopener">${j ? "otra publicación" : "ver aviso"}</a>`).join(" · ");
  const sup = a.sup_cat && Math.abs(a.sup_cat - (a.sup || 0)) > 1 ? `${fmt(a.sup)} m² (catastro ${fmt(a.sup_cat)})` : (a.sup ? fmt(a.sup) + " m²" : null);
  const parcela = a.smp ? esc(a.parc_emp && a.parc_emp !== a.smp ? a.parc_emp : a.smp) + (a.empar ? ` (${esc(a.empar)})` : a.coincide ? "" : " (no coincide con el aviso)") : null;
  const rent = a.r_dif != null ? `venta ${fmt(a.r_venta)} − costo ${fmt(a.r_costo)} = <b>${fmt(a.r_dif)}</b> USD/m² vendible (margen ${fmt(a.r_mar)} %)` : null;
  const html = `<div class="pop">
    <h3>${esc(a.dir || "(sin dirección)")}${a.loc ? " · " + esc(a.loc) : ""}</h3>
    <div class="meta"><span class="badge ${esc(a.res)}">${esc(RES_NAME[a.res] || a.res)}</span> ${esc(a.via || "")} · ${esc(a.tipo || "")} · ${esc(a.portal || "")}${a.pubs > 1 ? " ×" + a.pubs : ""}</div>
    <div style="margin-bottom:5px">${esc(a.tit)}</div>
    <table>
      ${row("Precio", usd(a.precio))}
      ${row("Superficie", sup)}
      ${row("Frente", a.frente ? fmt(a.frente, 1) + " m (catastro)" : null)}
      ${row("Parcela", parcela)}
      ${row("Distrito", esc(a.dist))}
      ${row("Altura", a.alt_u != null ? fmt(a.alt_u, 1) + " m unidad" + (a.alt_max && a.alt_max !== a.alt_u ? " · plano límite " + fmt(a.alt_max, 1) + " m" : "") : null)}
      ${row("Envolvente", a.pisos ? esc(a.pisos) + (a.plan ? " · planta " + fmt(a.plan) + " m²" : "") + (a.ef ? " × " + fmt(a.ef, 2) : "") : null)}
      ${row("m² construibles", a.m2 != null ? fmt(a.m2) : null)}
      ${row("Incidencia", a.inc != null ? fmt(a.inc, 1) + " USD/m²" + (a.inc_tot != null && a.inc_tot !== a.inc ? " · con plusvalía " + fmt(a.inc_tot, 1) : "") : null)}
      ${row("Plusvalía", a.plus != null ? usd(a.plus) : null)}
      ${row("Referencia 6062", a.inc_ref != null ? fmt(a.inc_ref, 1) + " USD/m²" : null)}
      ${row("Ratio", a.ratio != null ? "<b>" + fmt(a.ratio, 2) + "</b>" : null)}
      ${row("Rentabilidad", rent)}
      ${row("Protección", esc(a.prot))}
      ${row("Afectaciones", esc(a.afect))}
      ${row("Descarte", esc(a.motivo))}
      ${row("Publicado", esc(a.fecha))}
    </table>
    ${a.pot ? `<div class="long" style="color:var(--ink)"><b>Potencial extra:</b> ${esc(a.pot)}</div>` : ""}
    ${a.flags ? `<div class="long"><b>Flags:</b> ${esc(a.flags)}</div>` : ""}
    ${a.alertas ? `<div class="long"><b>Alertas:</b> ${esc(a.alertas)}</div>` : ""}
    <div style="margin-top:6px">${links} · ${catastroLink(a.lat, a.lon, a.dir_cat)} · ${svLink(a.lat, a.lon)}</div>
  </div>`;
  select(k);
  if (popup) popup.remove();
  popup = new maplibregl.Popup({maxWidth:"400px"}).setLngLat(lngLat).setHTML(html).addTo(map);
  popup.on("close", () => select(-1));
}
function openParcel(i, lngLat) {
  const p = P[i];
  const restr = ["", "catalogada", "distrito especial (reglas propias)"][p[9]];
  const html = `<div class="pop"><h3>SMP ${esc(p[0])}</h3>
    <div class="meta">${esc(p[12])}</div>
    <table>${row("Superficie", fmt(p[1]) + " m²")}
    ${row("Frente", p[7] ? fmt(p[7], 1) + " m" + (p[8] ? " (catastro)" : " (estimado con la manzana)") : null)}
    ${row("Distrito", esc(DATA.parcelas.distritos[p[10]]))}
    ${row("Altura", p[3] ? fmt(p[3], 1) + " m unidad" + (p[4] && p[4] > p[3] + 0.5 ? " · plano límite " + fmt(p[4], 1) + " m" : "") : (p[4] ? "plano límite " + fmt(p[4], 1) + " m" : "sin dato (ver Ciudad 3D)"))}
    ${row("Planta", p[5] ? fmt(p[5]) + " m² " + (p[6] ? "(Ciudad 3D)" : "(estimada: frente × fondo de la manzana)") : null)}
    ${row("m² construibles", p[2] != null ? "≈ " + fmt(p[2]) : "sin dato (ver Ciudad 3D)")}
    ${row("m² ÷ superficie", p[2] && p[1] ? fmt(p[2] / p[1], 2) : null)}
    ${row("Incidencia 6062", p[11] ? fmt(p[11]) + " UVA/m²" : null)}
    ${row("Restricción", restr)}</table>
    <div class="long">No está en venta en esta corrida (o el aviso no se pudo atar a la parcela). Estimación para comparar, no reemplaza a Ciudad 3D.</div>
    <div style="margin-top:6px">${catastroLink(lngLat.lat, lngLat.lng)} · ${svLink(lngLat.lat, lngLat.lng)}</div></div>`;
  select(-1);
  if (popup) popup.remove();
  popup = new maplibregl.Popup({maxWidth:"360px"}).setLngLat(lngLat).setHTML(html).addTo(map);
}
map.on("click", e => {
  const hit = map.queryRenderedFeatures(e.point, {layers:["pin", "av-fill"]});
  if (hit.length) return openListing(hit[0].properties.k, e.lngLat);
  const parc = map.queryRenderedFeatures(e.point, {layers:["parc-fill", "parc-m2"]});
  if (parc.length) openParcel(parc[0].properties.i, e.lngLat);
});
for (const l of ["pin", "av-fill"]) {
  map.on("mouseenter", l, () => map.getCanvas().style.cursor = "pointer");
  map.on("mouseleave", l, () => map.getCanvas().style.cursor = "");
}
</script>
</body>
</html>
"""
