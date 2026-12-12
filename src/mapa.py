"""Mapa de oportunidades de un municipio: imagen satelital + parcelas del padrón de ARBA + avisos de una corrida.

Un solo HTML que se abre en el navegador (necesita internet para el satélite y la librería del mapa):
  - avisos evaluados de la corrida: el polígono de su parcela si está en el catastro, si no un círculo en el pin;
    color según el ranking elegido en el menú (venta - incidencia, incidencia, m² construibles, USD por unidad...);
    menú de tipo de desarrollo (las listas del ranking de la Fase 6: multifamiliar, condicional, casas agrupadas,
    lotes; más grandes predios) y casillas por resultado (oportunidad, casi, gran predio, descartado)
  - capa que se prende y apaga: m² construibles de TODAS las parcelas del padrón (calculadora por parcela donde la
    zona admite multifamiliar y el lote cumple; si no, superficie x FOT de la zona; prorrateado por zona como en
    evaluate.py; zonas sin vivienda en gris)
  - contorno de parcelas, límites de zonas, nombres de calles, fondo satélite o calles

La corrida semanal lo genera al final (main.run, después del mail; config.yaml `mapa`) y deja una copia fechada en
`mapa.copiar_a`. A mano: python tools/mapa_oportunidades.py [runs/<corrida>]
Salida: runs/<corrida>/Mapa de oportunidades - <Municipio>.html
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import pyproj

from .config import ROOT, path
from .evaluate import NO_HOUSING, multifamiliar
from .locate import load_normativa

TO_DEG = pyproj.Transformer.from_crs(5347, 4326, always_xy=True)
SIMPLIFY_M = 0.15            # parcel outlines: drop vertices closer than this to the line (meters)
Q = 1e6                      # coordinates as integers of 1e-6 degree (~0.1 m)
RK = ("multifamiliar", "multifamiliar_condicional", "casas", "lotes")


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if x != x else x


def latest_run(slug: str = "san_isidro") -> Path | None:
    """Newest run with resultado.csv: runs/ for San Isidro, runs/<slug>/ for the other municipios."""
    base = ROOT / "runs" if slug == "san_isidro" else ROOT / "runs" / slug
    runs = sorted(p for p in base.iterdir()
                  if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{4}", p.name) and (p / "resultado.csv").exists())
    return runs[-1] if runs else None


def enabled(cfg: dict) -> bool:
    m = cfg.get("mapa") or {}
    return bool(m.get("activo")) and cfg["municipio"]["slug"] in (m.get("municipios") or [])


def copy_out(out: Path, run: Path, cfg: dict) -> Path | None:
    """Dated copy in mapa.copiar_a (the Drive folder), keeping the newest mapa.copias_a_conservar of them."""
    m = cfg.get("mapa") or {}
    if not m.get("copiar_a"):
        return None
    dest_dir = Path(m["copiar_a"]).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{out.stem} - {run.name[:10]}.html"
    shutil.copyfile(out, dest)
    keep = int(m.get("copias_a_conservar") or 0)
    if keep:
        pat = re.compile(re.escape(out.stem) + r" - \d{4}-\d{2}-\d{2}\.html")
        dated = sorted(p for p in dest_dir.iterdir() if pat.fullmatch(p.name))
        for old in dated[:-keep]:
            old.unlink()
    return dest


# ------------------------------------------------------------------ geometry
def encode(geom, ox: int, oy: int) -> list:
    """Polygon/MultiPolygon in EPSG:5347 -> [[ring, ...], ...] with each ring a flat delta-encoded integer list."""
    polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
    out = []
    for poly in polys:
        rings = []
        for ring in [poly.exterior, *poly.interiors]:
            xy = np.asarray(ring.coords)[:-1]
            if len(xy) < 3:
                continue
            lon, lat = TO_DEG.transform(xy[:, 0], xy[:, 1])
            pts = np.round(np.column_stack([lon, lat]) * Q).astype(np.int64)
            pts[:, 0] -= ox
            pts[:, 1] -= oy
            d = np.vstack([pts[:1], np.diff(pts, axis=0)])
            rings.append(d.ravel().tolist())
        if rings:
            out.append(rings)
    return out


# ------------------------------------------------------------------ m² construibles of every parcel
class ParcelM2:
    def __init__(self, padron, calc, normativa: dict, productos: dict):
        self.pad, self.calc, self.norm, self.p = padron, calc, normativa, productos

    def zone_fot(self, i: int, row: dict, s: float) -> tuple[float | None, str, str]:
        """(FOT, multifamiliar status, how) of one normativa row on parcel i. Mirrors evaluate.py: the calculator's
        effective FOT where multifamiliar fits the lot; else the zone's FOT."""
        st = multifamiliar(row, s, self.p)
        res = self.calc.calc([i], row["zona"], s) if self.calc and self.calc.available(row["zona"]) else None
        if res is not None and st != "No":
            if st == "Condicional":
                st = "Sí" if res["permitido"] and res.get("habilita") else "Condicional"
            else:
                st = "Sí" if res["permitido"] else "Condicional"
        if res and res["permitido"] and res.get("fot_efectivo"):
            return res["fot_efectivo"], st, f"{row['zona']} {res['alternativa']}, tope {res['tope']}"
        fot = _f(row["fot"])
        how = f"{row['zona']}: FOT {fot:g} de la zona" if fot else f"{row['zona']}: sin FOT"
        if res is not None and not res["permitido"]:
            how += " (el lote no cumple las condiciones del multifamiliar)"
        return fot, st, how

    def __call__(self, i: int) -> dict:
        p = self.pad.parcels[i]
        s = p["area"]
        shares = self.pad.zone_of(p["g"])
        out = {"m2": None, "mf": "", "zonas": "", "como": ""}
        if not shares or s <= 0:
            return out
        total, housing, status, hows = 0.0, False, [], []
        for z, sh in shares:
            rows = [x for x in self.norm.get(z, []) if x["regla_unidades"] != NO_HOUSING]
            if not rows:
                hows.append(f"{z}: sin vivienda")
                continue
            best = max((self.zone_fot(i, row, s) for row in rows), key=lambda t: t[0] or 0)
            if best[0]:
                housing = True
                total += sh * s * best[0]
            status.append((sh, best[1]))
            hows.append(best[2])
        out["zonas"] = " · ".join(f"{z} {sh:.0%}" for z, sh in shares)
        out["como"] = "; ".join(hows)
        if housing:
            out["m2"] = round(total)
        big = [st for sh, st in status if sh >= 0.25] or [st for _, st in status]
        out["mf"] = "Sí" if "Sí" in big else ("Condicional" if "Condicional" in big else "No")
        return out


def m2_breaks(cfg: dict) -> list[float]:
    """Color classes of the parcel layer (display only). Fixed, not quantiles: most parcels are 200-600 m2, so
    quantiles left every big lot in the same class. One cut is the multifamiliar minimum (criterio.m2_construibles_min)."""
    m = float((cfg.get("criterio") or {}).get("m2_construibles_min") or 1300)
    return sorted({300.0, 600.0, 1000.0, m, 2000.0, 4000.0})


FOT_BREAKS = [0.6, 0.8, 1.0, 1.2, 1.5, 1.8]


# ------------------------------------------------------------------ listings
def listing(r: dict) -> dict:
    """The fields the map needs from one row of resultado.csv (compact keys; texts as they come)."""
    g = lambda k: (r.get(k) or "").strip()       # noqa: E731
    n = lambda k: _f(r.get(k))                   # noqa: E731
    out = {
        "id": g("id"), "tit": g("titulo"), "url": g("url"), "otros": g("otros_links"), "portal": g("portal"),
        "dir": g("direccion"), "loc": g("localidad") or g("barrio_usado"), "tipo": g("tipologia"),
        "precio": n("precio_usd"), "sup": n("superficie_m2"), "sup_cat": n("superficie_catastro_m2"),
        "frente": n("frente_m"), "frente_f": g("frente_fuente"), "zona": g("zona"), "zonas_parc": g("zonas_parcela"),
        "fot": n("fot_usado"), "fot_f": g("fot_fuente"), "m2": n("m2_construibles"), "inc": n("incidencia_usd_m2"),
        "prod": g("mejor_producto"), "u": n("unidades_por_derecho"), "u_ap": n("unidades_con_aprobacion"),
        "usd_u": n("usd_por_unidad_derecho"), "ratio": n("ratio_compra_reventa"), "lote_est": n("valor_lote_estimado"),
        "res": g("resultado"), "via": g("via"), "motivo": g("motivo_descarte"), "ranking": g("ranking"),
        "flags": g("flags"), "alertas": g("alertas"), "calc": g("calculadora"), "englob": g("englobamiento"),
        "ubic": g("ubicacion_catastral"), "partidas": g("partidas_catastro"), "conf": g("flag_confianza"),
        "gran": g("gran_predio") == "True", "mf": g("multifamiliar_estado"), "pubs": n("cantidad_publicaciones"),
        "fecha": g("fecha_publicacion"), "lat": n("lat_usada"), "lon": n("lon_usada"),
        "r_dif": n("rent_diferencia_usd_m2"), "r_mar": n("rent_margen_pct"), "r_venta": n("rent_venta_usd_m2"),
        "r_costo": n("rent_costo_total_usd_m2"), "r_por": g("rent_por"),
    }
    rk = {}
    for prod in RK:
        if g(f"rk_{prod}_indicador"):
            rk[prod] = {k: (n(f"rk_{prod}_{k}") if k != "nota" else g(f"rk_{prod}_{k}"))
                        for k in ("puesto", "indicador", "venta", "incidencia", "nota")}
    out["rk"] = rk
    return {k: v for k, v in out.items() if v not in ("", None, {})}


def build(run: Path, cfg: dict) -> Path:
    """Writes run/Mapa de oportunidades - <Municipio>.html from run/resultado.csv and the padrón."""
    muni = cfg["municipio"]["nombre"]
    z, c = cfg["zonificacion"], cfg["parcela"]
    t0 = time.time()

    from .padron import Padron
    padron = Padron(c["padron"], path(z["calles_geojson"]), ROOT, path(z["zonas_geojson"]), c.get("parametros"))
    if c.get("calculadora_tipo") in ("pba", "tigre"):      # Tigre y San Fernando, as in main.py
        from .calculadora_pba import CalculadoraPBA
        calc = CalculadoraPBA(padron, cfg)
    else:
        from .calculadora import Calculadora
        calc = Calculadora(padron, c["padron"])
    normativa = load_normativa(cfg)
    print(f"padrón: {len(padron.parcels)} parcelas ({time.time() - t0:.0f} s)")

    # every parcel: geometry + m² construibles
    lon0, lat0 = TO_DEG.transform(*padron.parcels[0]["g"].centroid.coords[0])
    ox, oy = int(round(lon0 * Q)), int(round(lat0 * Q))
    m2f = ParcelM2(padron, calc, normativa, cfg.get("productos") or {})
    geoms, props, zlabels, hows = [], [], {}, {}
    errors = 0
    for i, p in enumerate(padron.parcels):
        try:
            info = m2f(i)
        except Exception:                                  # noqa: BLE001 - the parcel is drawn without m²
            errors += 1
            info = {"m2": None, "mf": "", "zonas": "", "como": "error de la calculadora"}
        geoms.append(encode(p["g"].simplify(SIMPLIFY_M, preserve_topology=True), ox, oy))
        zi = zlabels.setdefault(info["zonas"], len(zlabels))
        hi = hows.setdefault(info["como"], len(hows))
        frente = round(sum(p["frentes"].values()), 1)
        props.append([p["pda"], round(p["area"]), info["m2"], {"Sí": 2, "Condicional": 1}.get(info["mf"], 0),
                      zi, hi, frente])
    print(f"m² construibles: {sum(1 for pr in props if pr[2])} parcelas con vivienda, "
          f"{errors} errores de la calculadora")

    # listings of the run
    by_pda = defaultdict(list)
    for i, p in enumerate(padron.parcels):
        by_pda[p["pda"]].append(i)
    with open(run / "resultado.csv", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    items, poly_n = [], 0
    for r in rows:
        if not r.get("lat_usada") or not (r.get("m2_construibles") or r.get("resultado") != "descartado"):
            continue
        it = listing(r)
        idx = sorted({i for pda in (r.get("partidas_catastro") or "").split() for i in by_pda.get(pda, [])})
        if idx:
            it["parc"] = idx
            poly_n += 1
        items.append(it)
    print(f"avisos en el mapa: {len(items)} ({poly_n} con su parcela, {len(items) - poly_n} como punto)")

    # remates judiciales del Boletín Oficial (src/remates.py): solo inmueble entero y > remates.m2_construibles_min
    from . import remates
    auctions, review = remates.for_map(cfg, ROOT, padron, props, by_pda)
    if auctions or review:
        print(f"remates judiciales en el mapa: {len(auctions)}; para revisar (no van al mapa): {len(review)}")
        for why, r in review:
            print(f"  revisar · {' '.join(r['partidas']) or 'sin partida'} · {why}")

    zones = json.loads(path(z["zonas_geojson"]).read_text(encoding="utf-8"))
    from shapely.geometry import mapping, shape
    zf = []
    for f in zones["features"]:
        if not f.get("geometry"):
            continue
        gz = shape(f["geometry"]).simplify(0.00001, preserve_topology=True)
        gj = json.loads(json.dumps(mapping(gz)), parse_float=lambda x: round(float(x), 6))
        zf.append({"type": "Feature", "properties": {"zona": f["properties"].get("zona", "")}, "geometry": gj})

    data = {
        "municipio": muni, "corrida": run.name, "origen": [ox, oy],
        "parcelas": {"g": geoms, "p": props, "zonas": list(zlabels), "como": list(hows),
                     "cortes_m2": m2_breaks(cfg), "cortes_fot": FOT_BREAKS},
        "avisos": items,
        "remates": auctions,
        "remates_min": (cfg.get("remates") or {}).get("m2_construibles_min"),
        "zonas": {"type": "FeatureCollection", "features": zf},
    }
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.replace("__TITLE__", f"Mapa de oportunidades - {muni} - corrida {run.name}").replace("__DATA__", blob)
    out = run / f"Mapa de oportunidades - {muni}.html"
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
<div id="panel">
  <h1>Oportunidades · <span id="muni"></span></h1>
  <div class="sub">Corrida <span id="run"></span> · clic en un lote para ver el detalle</div>

  <label class="f" for="metric">Ranking (color de los avisos)</label>
  <select id="metric"></select>
  <label class="f" for="product">Tipo de desarrollo</label>
  <select id="product"></select>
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
        <select id="parc-metric" style="margin:3px 0"><option value="m2">m² construibles</option><option value="fot">FOT efectivo (m² ÷ superficie)</option></select>
        <label><input type="checkbox" id="t-onlymf"> solo donde se admite multifamiliar</label>
        <div class="legend-lab" style="justify-content:flex-start;gap:4px"><span id="leg2-a"></span><span id="leg2-b"></span></div>
        <div class="legend" id="leg2" style="margin-top:2px"></div>
        <div class="legend-lab ticks" id="leg2-ticks"></div>
        <div class="legend-note">Gris: zona sin vivienda. Calculadora por parcela donde el multifamiliar entra; si no, superficie × FOT de la zona.</div>
      </div>
      <label id="rem-tog" style="display:none"><input type="checkbox" id="t-remates" checked> <span style="color:#e0218a">■</span> Remates judiciales (<span id="rem-n"></span>): inmueble entero, más de <span id="rem-min"></span> m² construibles</label>
      <label><input type="checkbox" id="t-outline" checked> Contorno de parcelas</label>
      <label><input type="checkbox" id="t-zonas"> Límites de zonas</label>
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
const P = DATA.parcelas.p;   // [partida, superficie, m2, mf(2 sí,1 cond,0 no), zonas idx, cómo idx, frente]
const parcelFC = {type:"FeatureCollection", features: P.map((p, i) => ({type:"Feature", id:i,
  properties:{i, m2:p[2] ?? -1, fot: p[2] && p[1] ? p[2]/p[1] : -1, mf:p[3]},
  geometry:{type:"MultiPolygon", coordinates: ringsOf(i)}}))};

// ---------- metrics and products
const PRODUCTS = [
  ["todos", "Todos los evaluados"], ["multifamiliar", "Multifamiliar"],
  ["multifamiliar_condicional", "Multifamiliar condicional"], ["casas", "Casas agrupadas"],
  ["lotes", "Lotes (loteo)"], ["gran_predio", "Gran predio (≥ 3.000 m²)"]];
const inProduct = (a, p) => p === "todos" ? true : p === "gran_predio" ? !!a.gran : !!(a.rk && a.rk[p]);
const rkOf = (a, p) => a.rk ? (p in a.rk ? a.rk[p] : null) : null;
const bestRk = a => a.rk ? Object.values(a.rk).reduce((b, r) => (!b || r.indicador > b.indicador) ? r : b, null) : null;
const METRICS = [
  {id:"vi", name:"Venta − incidencia (USD/m²)", better:"high", unit:"USD/m²",
   get:(a,p) => { const r = RK_PRODUCTS.includes(p) ? rkOf(a,p) : bestRk(a); return r ? r.indicador : null; },
   note:"Indicador del ranking de la Fase 6 (venta del producto en la localidad − incidencia). Solo avisos que entran en alguna lista del ranking; con «Todos», el mejor producto de cada aviso."},
  {id:"r_dif", name:"Venta − costo total (USD/m²)", better:"high", unit:"USD/m²", get:a => a.r_dif ?? null,
   note:"Rentabilidad esperada de la Fase 5: venta del producto en la localidad − (incidencia + obra). Solo oportunidades, casi y grandes predios."},
  {id:"r_mar", name:"Margen sobre costo (%)", better:"high", unit:"%", get:a => a.r_mar ?? null, note:"(Venta − costo total) ÷ costo total."},
  {id:"inc", name:"Incidencia (USD/m² vendible)", better:"low", unit:"USD/m²",
   get:(a,p) => { const r = RK_PRODUCTS.includes(p) ? rkOf(a,p) : null; return r ? r.incidencia : a.inc ?? null; },
   note:"Precio ÷ m² construibles (fracción vendible 1,0). Con un tipo de desarrollo elegido, la incidencia de ese producto en el ranking (casas y lotes: sobre m² de terreno vendible)."},
  {id:"m2", name:"m² construibles", better:"high", unit:"m²", get:a => a.m2 ?? null, note:"Según código (calculadora por parcela cuando la parcela está confirmada)."},
  {id:"puesto", name:"Puesto en el ranking del producto", better:"low", unit:"#",
   get:(a,p) => { const r = RK_PRODUCTS.includes(p) ? rkOf(a,p) : null; return r && r.puesto ? r.puesto : null; },
   note:"Elegí un tipo de desarrollo (multifamiliar, casas, lotes). Solo parcelas confirmadas tienen puesto; el resto es «revisar a mano»."},
  {id:"usd_u", name:"USD por unidad (por derecho)", better:"low", unit:"USD", get:a => a.usd_u ?? null, note:"Precio ÷ unidades por derecho del mejor producto."},
  {id:"u", name:"Unidades por derecho", better:"high", unit:"u.", get:a => a.u ?? null, note:"Del mejor producto por derecho (multifamiliar, agrupadas o lotes)."},
  {id:"ratio", name:"Precio ÷ valor de reventa en lotes", better:"low", unit:"×", get:a => a.ratio ?? null, note:"USD por unidad ÷ valor de un lote chico de la localidad. La regla de loteo pide ≤ 0,6."},
  {id:"precio", name:"Precio", better:"low", unit:"USD", get:a => a.precio ?? null, note:"Más oscuro = más barato."},
  {id:"sup", name:"Superficie del lote", better:"high", unit:"m²", get:a => a.sup ?? null, note:""},
];
const RK_PRODUCTS = ["multifamiliar", "multifamiliar_condicional", "casas", "lotes"];
const RESULTS = [["oportunidad","Oportunidad"],["casi","Casi"],["gran_predio","Gran predio"],["descartado","Descartado"]];
// sequential one-hue ramps, light -> dark (darkest = best)
const BLUE = ["#b7d3f6","#86b6ef","#5598e7","#2a78d6","#1c5cab","#104281","#0a2a52"];
const ORANGE = ["#fde3d3","#f9bf9c","#f39566","#eb6834","#c94f1f","#9a3a14","#6b270b"];
const NODATA = "#a3a39e";

// only the metrics with data in this run (Tigre and San Fernando have no Fase 6 ranking yet): the first one is the default
const hasData = m => DATA.avisos.some(a => ["todos", ...RK_PRODUCTS].some(p => m.get(a, p) != null));
for (const m of METRICS.filter(hasData)) $("metric").add(new Option(m.name, m.id));
for (const [v, t] of PRODUCTS) if (DATA.avisos.some(a => inProduct(a, v))) $("product").add(new Option(t, v));
for (const [v, t] of RESULTS) $("results").insertAdjacentHTML("beforeend",
  `<label><input type="checkbox" value="${v}" checked> ${t}</label>`);

// ---------- map
const HAD_HASH = /^#\d/.test(location.hash);     // a shared link keeps its view; otherwise fit the listings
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
  map.addSource("parcelas", {type:"geojson", data: parcelFC, tolerance: 0.2});
  map.addSource("zonas", {type:"geojson", data: DATA.zonas});
  map.addSource("avisos", {type:"geojson", data: {type:"FeatureCollection", features:[]}});
  map.addSource("pines", {type:"geojson", data: {type:"FeatureCollection", features:[]}});
  map.addLayer({id:"parc-fill", type:"fill", source:"parcelas", paint:{"fill-color":"#000", "fill-opacity":0}});
  map.addLayer({id:"parc-m2", type:"fill", source:"parcelas", layout:{visibility:"none"},
                paint:{"fill-color":"#000", "fill-opacity":0.62}});
  map.addLayer({id:"parc-line", type:"line", source:"parcelas", minzoom:15,
                paint:{"line-color":"#ffffff", "line-width":["interpolate",["linear"],["zoom"],15,0.3,18,0.9], "line-opacity":0.55}});
  map.addLayer({id:"zonas-line", type:"line", source:"zonas", layout:{visibility:"none"},
                paint:{"line-color":"#ffd84d", "line-width":1.6, "line-opacity":0.9}});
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
  const RM = DATA.remates || [];
  map.addSource("remates", {type:"geojson", data:{type:"FeatureCollection", features: RM.map((r, k) => ({type:"Feature",
    properties:{k}, geometry:{type:"MultiPolygon", coordinates:r.parc.flatMap(i => ringsOf(i))}}))}});
  map.addSource("remates-pt", {type:"geojson", data:{type:"FeatureCollection", features: RM.map((r, k) => ({type:"Feature",
    properties:{k}, geometry:{type:"Point", coordinates: ringsOf(r.parc[0])[0][0].reduce((a, c, j, arr) =>
      [a[0] + c[0] / arr.length, a[1] + c[1] / arr.length], [0, 0])}}))}});
  map.addLayer({id:"rem-fill", type:"fill", source:"remates", paint:{"fill-color":"#e0218a", "fill-opacity":0.55}});
  map.addLayer({id:"rem-line", type:"line", source:"remates", paint:{"line-color":"#e0218a", "line-width":3}});
  map.addLayer({id:"rem-pt", type:"circle", source:"remates-pt", maxzoom:15,
                paint:{"circle-color":"#e0218a", "circle-radius":7, "circle-stroke-color":"#ffffff", "circle-stroke-width":2}});
  if (RM.length) { $("rem-tog").style.display = ""; $("rem-n").textContent = RM.length; $("rem-min").textContent = fmt(DATA.remates_min); }
  styleParcels();
  refresh();
});

// ---------- listings: filter, color, legend, top list
function rankColors(vals, better) {
  // quantile classes over the visible values: class 6 (darkest) = best
  const sorted = [...vals].sort((a, b) => a - b), n = sorted.length;
  const cls = v => { if (n < 2) return 6; let lo = 0, hi = n; while (lo < hi) { const m = (lo+hi)>>1; if (sorted[m] < v) lo = m+1; else hi = m; }
                     const q = Math.min(6, Math.floor(lo / n * 7)); return better === "high" ? q : 6 - q; };
  return {cls, sorted};
}
let current = [];
function refresh() {
  const m = METRICS.find(x => x.id === $("metric").value), p = $("product").value;
  const res = new Set([...$("results").querySelectorAll("input:checked")].map(x => x.value));
  const vis = DATA.avisos.map((a, k) => ({a, k, v: m.get(a, p)}))
                .filter(o => inProduct(o.a, p) && res.has(o.a.res) && (o.v != null || $("t-nodata").checked));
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
  // no-data features drawn first (below)
  const ord = f => f.properties.nd ? 0 : 1;
  polys.sort((x, y) => ord(x) - ord(y)); pins.sort((x, y) => ord(x) - ord(y));
  map.getSource("avisos").setData({type:"FeatureCollection", features:polys});
  map.getSource("pines").setData({type:"FeatureCollection", features:pins});
  // legend
  $("leg").innerHTML = BLUE.map(c => `<span style="background:${c}"></span>`).join("");
  const fv = v => m.unit === "USD" ? usd(v) : m.unit === "×" ? fmt(v, 2) : m.unit === "%" ? fmt(v) + " %" : fmt(v, m.id === "u" || m.id === "puesto" ? 0 : 0) + (m.unit === "#" || m.unit === "u." ? "" : " " + m.unit);
  if (sorted.length) {
    const worst = m.better === "high" ? sorted[0] : sorted[sorted.length-1], best = m.better === "high" ? sorted[sorted.length-1] : sorted[0];
    $("leg-a").textContent = "peor " + fv(worst); $("leg-b").textContent = "mejor " + fv(best);
  } else { $("leg-a").textContent = ""; $("leg-b").textContent = ""; }
  $("leg-note").innerHTML = esc(m.note) + ` Colores por séptimos de los avisos visibles. <span style="color:${NODATA}">■</span> sin dato. Polígono = parcela del catastro; círculo = sin parcela confirmada (pin del aviso).`;
  $("count").textContent = `${vis.length} avisos visibles · ${withV.length} con dato · ${polys.length} con parcela`;
  // top 15
  const top = withV.sort((x, y) => m.better === "high" ? y.v - x.v : x.v - y.v).slice(0, 15);
  current = top;
  $("top").innerHTML = top.map((o, j) => `<li data-k="${o.k}"><span class="sw" style="background:${o.c}"></span>
      <span class="t">${j+1}. ${esc(o.a.dir || o.a.tit)}${o.a.loc ? " · " + esc(o.a.loc) : ""}</span><span class="v">${esc(fv(o.v))}</span></li>`).join("");
}
$("top").addEventListener("click", e => {
  const li = e.target.closest("li"); if (!li) return;
  const a = DATA.avisos[+li.dataset.k];
  map.flyTo({center:[a.lon, a.lat], zoom:Math.max(map.getZoom(), 18)});
  openListing(+li.dataset.k, [a.lon, a.lat]);
});
["metric", "product", "t-nodata"].forEach(id => $(id).addEventListener("change", refresh));
$("results").addEventListener("change", refresh);

// ---------- parcel layer (m² construibles of every parcel)
function steps(prop, breaks, ramp) {
  const e = ["step", ["get", prop], ramp[0]];
  breaks.forEach((b, j) => e.push(b, ramp[Math.round((j+1) * (ramp.length-1) / breaks.length)]));
  return ["case", ["<", ["get", prop], 0], NODATA, e];
}
function styleParcels() {
  const metric = $("parc-metric").value;
  const breaks = metric === "m2" ? DATA.parcelas.cortes_m2 : DATA.parcelas.cortes_fot;
  map.setPaintProperty("parc-m2", "fill-color", steps(metric, breaks, ORANGE));
  map.setFilter("parc-m2", $("t-onlymf").checked ? ["==", ["get", "mf"], 2] : null);
  const f = v => metric === "m2" ? fmt(v) : fmt(v, 2);
  const cols = [ORANGE[0], ...breaks.map((b, j) => ORANGE[Math.round((j+1) * (ORANGE.length-1) / breaks.length)])];
  const labs = ["< " + f(breaks[0]), ...breaks.map(b => "≥ " + f(b))];
  $("leg2").innerHTML = cols.map((c, j) => `<span style="background:${c}" title="${labs[j]}"></span>`).join("");
  $("leg2-a").textContent = metric === "m2" ? "m²:" : "FOT:";
  $("leg2-b").innerHTML = "";
  $("leg2-ticks").innerHTML = labs.map(l => `<span>${l.replace("≥ ", "")}</span>`).join("");
}
const vis = (id, on) => map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
$("t-parcm2").addEventListener("change", e => { vis("parc-m2", e.target.checked); $("parc-opts").style.display = e.target.checked ? "" : "none"; });
$("parc-metric").addEventListener("change", styleParcels);
$("t-onlymf").addEventListener("change", styleParcels);
$("t-outline").addEventListener("change", e => vis("parc-line", e.target.checked));
$("t-remates").addEventListener("change", e => ["rem-fill", "rem-line", "rem-pt"].forEach(l => vis(l, e.target.checked)));
$("t-zonas").addEventListener("change", e => vis("zonas-line", e.target.checked));
$("t-labels").addEventListener("change", e => vis("lab", e.target.checked));
$("t-sat").addEventListener("change", e => { vis("sat", e.target.checked); vis("osm", !e.target.checked); });

// ---------- popups
const RES_NAME = {oportunidad:"Oportunidad", casi:"Casi", gran_predio:"Gran predio", descartado:"Descartado"};
const PROD_NAME = {multifamiliar:"Multifamiliar", multifamiliar_condicional:"Multifamiliar condicional", casas:"Casas agrupadas", lotes:"Lotes"};
const row = (k, v) => v == null || v === "" || v === "—" ? "" : `<tr><td>${k}</td><td>${v}</td></tr>`;
let popup = null;
function select(k) {
  map.setFilter("av-sel", ["==", ["get","k"], k]); map.setFilter("pin-sel", ["==", ["get","k"], k]);
}
function openListing(k, lngLat) {
  const a = DATA.avisos[k];
  const links = [a.url, ...(a.otros || "").split(/\s+/).filter(Boolean)].map((u, j) =>
    `<a href="${esc(u)}" target="_blank" rel="noopener">${j ? "otra publicación" : "ver aviso"}</a>`).join(" · ");
  const sv = a.lat ? `<a href="https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${a.lat},${a.lon}" target="_blank" rel="noopener">Street View</a>` : "";
  const rk = a.rk ? Object.entries(a.rk).map(([p, r]) =>
    `${PROD_NAME[p]}${r.puesto ? " #" + fmt(r.puesto) : " (revisar a mano)"}: venta ${fmt(r.venta)} − incidencia ${fmt(r.incidencia)} = <b>${fmt(r.indicador)}</b> USD/m²`).join("<br>") : "";
  const sup = a.sup_cat && Math.abs(a.sup_cat - (a.sup || 0)) > 1 ? `${fmt(a.sup)} m² (catastro ${fmt(a.sup_cat)})` : (a.sup ? fmt(a.sup) + " m²" : null);
  const html = `<div class="pop">
    <h3>${esc(a.dir || "(sin dirección)")}${a.loc ? " · " + esc(a.loc) : ""}</h3>
    <div class="meta"><span class="badge ${esc(a.res)}">${esc(RES_NAME[a.res] || a.res)}</span> ${esc(a.via || "")} · ${esc(a.tipo || "")} · ${esc(a.portal || "")}${a.pubs > 1 ? " ×" + a.pubs : ""}</div>
    <div style="margin-bottom:5px">${esc(a.tit)}</div>
    <table>
      ${row("Precio", usd(a.precio))}
      ${row("Superficie", sup)}
      ${row("Frente", a.frente ? fmt(a.frente, 1) + " m (" + esc(a.frente_f) + ")" : null)}
      ${row("Zona", esc(a.zona) + (a.zonas_parc && a.zonas_parc !== a.zona + " 100%" ? " · parcela: " + esc(a.zonas_parc) : ""))}
      ${row("FOT usado", a.fot != null ? fmt(a.fot, 2) + " (" + esc(a.fot_f) + ")" : null)}
      ${row("m² construibles", a.m2 != null ? fmt(a.m2) : null)}
      ${row("Incidencia", a.inc != null ? fmt(a.inc, 1) + " USD/m²" : null)}
      ${row("Mejor producto", esc(a.prod))}
      ${row("Unidades", a.u != null ? fmt(a.u) + " por derecho" + (a.u_ap != null ? " / " + fmt(a.u_ap) + " con aprobación" : "") : null)}
      ${row("USD por unidad", a.usd_u != null ? usd(a.usd_u) : null)}
      ${row("Ratio reventa", a.ratio != null ? fmt(a.ratio, 2) : null)}
      ${row("Rentabilidad", a.r_dif != null ? `venta ${fmt(a.r_venta)} − costo ${fmt(a.r_costo)} = <b>${fmt(a.r_dif)}</b> USD/${esc(a.r_por || "m²")} (margen ${fmt(a.r_mar)} %)` : null)}
      ${row("Multifamiliar", esc(a.mf))}
      ${row("Parcela", a.ubic ? esc(a.ubic) + (a.partidas ? " · partida " + esc(a.partidas) : "") : null)}
      ${row("Descarte", esc(a.motivo))}
      ${row("Publicado", esc(a.fecha))}
    </table>
    ${rk ? `<div class="long" style="color:var(--ink)">${rk}</div>` : ""}
    ${a.calc ? `<div class="long"><b>Calculadora:</b> ${esc(a.calc)}</div>` : ""}
    ${a.englob ? `<div class="long"><b>Englobamiento:</b> ${esc(a.englob)}</div>` : ""}
    ${a.flags ? `<div class="long"><b>Flags:</b> ${esc(a.flags)}</div>` : ""}
    ${a.alertas ? `<div class="long"><b>Alertas:</b> ${esc(a.alertas)}</div>` : ""}
    <div style="margin-top:6px">${links}${sv ? " · " + sv : ""}</div>
  </div>`;
  select(k);
  if (popup) popup.remove();
  popup = new maplibregl.Popup({maxWidth:"400px"}).setLngLat(lngLat).setHTML(html).addTo(map);
  popup.on("close", () => select(-1));
}
function openParcel(i, lngLat) {
  const p = P[i], mf = ["No", "Condicional", "Sí"][p[3]];
  const html = `<div class="pop"><h3>Partida ${esc(p[0])}</h3>
    <table>${row("Superficie", fmt(p[1]) + " m²")}${row("Frente", p[6] ? fmt(p[6], 1) + " m" : null)}
    ${row("Zonas", esc(DATA.parcelas.zonas[p[4]]))}
    ${row("m² construibles", p[2] != null ? fmt(p[2]) : "sin vivienda")}
    ${row("FOT efectivo", p[2] && p[1] ? fmt(p[2] / p[1], 2) : null)}
    ${row("Multifamiliar", mf)}</table>
    <div class="long">${esc(DATA.parcelas.como[p[5]])}</div>
    <div class="long">No está en venta en esta corrida (o el aviso no se pudo atar a la parcela).</div></div>`;
  select(-1);
  if (popup) popup.remove();
  popup = new maplibregl.Popup({maxWidth:"360px"}).setLngLat(lngLat).setHTML(html).addTo(map);
}
function openRemate(k, lngLat) {
  const r = DATA.remates[k];
  const d = iso => iso ? iso.split("-").reverse().join("/") : null;
  const html = `<div class="pop">
    <h3>Remate judicial · ${esc(r.direccion || "partida " + r.pda)}</h3>
    <div class="meta"><span class="badge" style="background:#e0218a;color:#fff">Remate</span> Boletín Oficial del ${esc(d(r.fecha_boletin) || "?")}</div>
    <table>
      ${row("Puja", r.inicio || r.fin ? `del ${esc(d(r.inicio) || "?")} al <b>${esc(d(r.fin) || "?")}</b>` : "fecha no leída: ver edicto")}
      ${row("Base", esc(r.base))}
      ${row("m² construibles", fmt(r.m2))}
      ${row("Superficie", fmt(r.sup) + " m² (padrón)")}
      ${row("Partida", esc(r.pda))}
      ${row("Nomenclatura", esc(r.nomenclatura))}
      ${row("Juzgado", esc(r.juzgado))}
      ${row("Autos", esc(r.autos))}
      ${row("Depósito", esc(r.deposito))}
      ${row("Seña", esc(r.senia))}
      ${row("Visitas", esc(r.visitas))}
      ${row("Ocupación", esc(r.ocupacion))}
      ${row("Deudas", (r.deudas || []).map(esc).join("<br>"))}
    </table>
    <div class="long">Datos leídos del edicto de forma automática: confirmar con el texto antes de decidir.</div>
    <details style="margin-top:4px"><summary>Texto del edicto</summary><div class="long">${esc(r.texto)}</div></details>
    ${r.url ? `<div style="margin-top:6px"><a href="${esc(r.url)}" target="_blank" rel="noopener">Boletín Oficial</a></div>` : ""}
  </div>`;
  select(-1);
  if (popup) popup.remove();
  popup = new maplibregl.Popup({maxWidth:"420px"}).setLngLat(lngLat).setHTML(html).addTo(map);
}
map.on("click", e => {
  const rem = map.getLayer("rem-fill") ? map.queryRenderedFeatures(e.point, {layers:["rem-pt", "rem-fill"]}) : [];
  if (rem.length) return openRemate(rem[0].properties.k, e.lngLat);
  const hit = map.queryRenderedFeatures(e.point, {layers:["pin", "av-fill"]});
  if (hit.length) return openListing(hit[0].properties.k, e.lngLat);
  const parc = map.queryRenderedFeatures(e.point, {layers:["parc-fill"]});
  if (parc.length) openParcel(parc[0].properties.i, e.lngLat);
});
for (const l of ["pin", "av-fill", "rem-fill", "rem-pt"]) {
  map.on("mouseenter", l, () => map.getCanvas().style.cursor = "pointer");
  map.on("mouseleave", l, () => map.getCanvas().style.cursor = "");
}
</script>
</body>
</html>
"""
