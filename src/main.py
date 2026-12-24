"""Weekly run: fetch -> normalize -> locate -> evaluate -> dedupe -> Sheet -> mail.

    python -m src.main                              # full run (what the scheduled task executes)
    python -m src.main --reusar runs/2026-09-26     # reprocess a previous download, no portal requests
    python -m src.main --sin-sheet --sin-mail       # local only: runs/<fecha>/resultado.csv + console
"""

import argparse
import csv
import json
import os
import re
import traceback
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import comparables, englobamiento, fetch, ranking, rentabilidad
from .catastro import Catastro
from .config import DEFAULT_MUNICIPIO, ROOT, load_config, path
from .dedupe import dedupe, share_front, share_surface
from .evaluate import address_unknown, evaluate, front_matters, lot_product, sections
from .flags import flags
from .barrios_cerrados import BarriosCerrados
from .locate import Locator, mark_generic_pins, republished_at
from .normalize import FIELDS, dollar_health, from_mercadolibre, from_zonaprop, normalize

COLUMNS = FIELDS + [
    "resultado", "via", "motivo_descarte", "alertas", "flags", "cantidad_publicaciones", "otros_links", "ids_duplicados",
    "precio_original", "cotizacion_usada",
    "superficie_fuente", "superficie_terreno_m2", "superficie_total_m2", "superficie_cubierta_m2",
    "frente_m", "fondo_m", "frente_fuente", "frente_catastro_m", "superficie_catastro_m2", "partidas_catastro",
    "flag_confianza", "lat_usada", "lon_usada", "barrio_usado", "localidad",
    "zona", "fot_zona", "distancia_borde_m", "zonas_cercanas", "zonas_candidatas", "distancia_zona_c_o_i_m",
    "zona_fot_usado", "fot_usado", "fot_fuente", "fot_efectivo", "limite_fot", "fos_efectivo", "superficie_util_m2", "m2_construibles", "incidencia_usd_m2",
    # Fase 4 (productos.activo): units per product in the most favorable nearby zone
    "zona_unidades", "relevancia", "mejor_producto", "lotes_frente_propio", "lotes_calle_interna", "agrupadas_calle",
    "agrupadas_acceso_comun", "multifamiliar_unidades", "ue_unidades", "unidades_por_derecho",
    "unidades_con_aprobacion", "usd_por_unidad_derecho", "usd_por_unidad_aprobacion", "unidades_loteo",
    "usd_por_unidad_loteo", "mediana_usd_m2_lote", "comparables_n", "comparables", "valor_lote_estimado",
    "ratio_compra_reventa",
    "requiere_cloaca", "gran_predio",
    "tipologia_portal",
] + rentabilidad.COLUMNS + [
    # Fase 6 (parcela.activo): the cadastral parcel of the listing, found from its pin and its address
    "ubicacion_catastral", "zonas_parcela", "candidatas_catastro", "street_view_candidatas", "superficie_distinta_catastro",
    "m2_calculadora", "fot_calculadora", "tope_calculadora", "calculadora",
] + englobamiento.COLUMNS + ["multifamiliar_estado"] + ranking.COLUMNS + [
    "barrio_cerrado",       # Gonzalo, 12/12/2026: why the listing is in a barrio cerrado (src/barrios_cerrados.py)
]
MAPPERS = {"zonaprop": from_zonaprop, "mercadolibre": from_mercadolibre}


def _use_cadastre(r: dict, cat: dict | None) -> None:
    """The lot's street front from ARBA: all its FRENTE sides, so a corner adds both streets. The text wins only
    if it states a longer front (the match may be a neighbouring parcel)."""
    if not cat:
        return
    r["frente_catastro_m"], r["superficie_catastro_m2"] = cat["frente"], cat["superficie"]
    r["partidas_catastro"] = " ".join(cat["partidas"])
    if not cat["frente"]:
        r["alertas"].append("catastro_sin_frente (posible predio interno)")
    elif cat["frente"] >= (r.get("frente_m") or 0):
        r["frente_m"], r["frente_fuente"] = cat["frente"], "catastro"


class _Parcels:
    """Fase 6 (parcela.activo): each listing's cadastral parcel from the local padrón (src/padron.py)."""

    def __init__(self, cfg: dict):
        from .padron import Padron
        self.c, self.cfg = cfg["parcela"], cfg
        self.error, self.padron, self.minor = None, None, []
        self.states = Counter()
        try:
            z = cfg["zonificacion"]
            self.padron = Padron(self.c["padron"], path(z["calles_geojson"]), ROOT, path(z["zonas_geojson"]),
                                 self.c.get("parametros"))
        except (FileNotFoundError, OSError, ValueError, KeyError) as e:
            self.error = (f"no se pudo cargar el padrón catastral ({type(e).__name__}: {e}); "
                          "se usa la regla de antes (correr tools/fase6_padron.py)")
            print(self.error)
        self.generic, self.georef = set(), {}
        self.calculadora = None
        if self.padron:
            if self.c.get("calculadora_tipo") in ("pba", "tigre"):   # Tigre y San Fernando (src/calculadora_pba.py)
                from .calculadora_pba import CalculadoraPBA
                self.calculadora = CalculadoraPBA(self.padron, cfg)
            else:
                from .calculadora import Calculadora
                self.calculadora = Calculadora(self.padron, self.c["padron"])

    def prepare(self, rows: list[dict]) -> None:
        """Before locating: the pins publishers reuse for many streets, and the street numbers from Georef."""
        if not self.padron:
            return
        from .padron import generic_pins, georef_batch, georef_query
        self.generic = generic_pins(rows)
        if self.generic:
            n = sum(1 for r in rows if self.generic_pin(r))
            self.minor.append(f"{len(self.generic)} pines genéricos (el mismo pin en avisos de calles distintas, "
                              f"{n} avisos): no se usan como ubicación")
        cache_file = ROOT / "data" / "cache_georef.json"
        self.georef = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
        try:
            georef_batch([georef_query(r) for r in rows if not r["motivo_descarte"]], self.c["departamento_georef"],
                         "Buenos Aires", self.georef)
            cache_file.write_text(json.dumps(self.georef, ensure_ascii=False), encoding="utf-8")
        except Exception as e:                            # noqa: BLE001 - without Georef the whole street is searched
            self.minor.append(f"API Georef sin respuesta ({type(e).__name__}): se buscó en la calle entera")

    def generic_pin(self, r: dict) -> bool:
        return bool(r.get("pin_generico")) or r.get("lat") is not None and (round(float(r["lat"]), 5), round(float(r["lon"]), 5)) in self.generic

    def apply(self, r: dict, locator) -> bool:
        """True if the parcel is confirmed and its zone replaces the pin's."""
        if not self.padron:
            return False
        from .normalize import surface_is_covered
        from .padron import apply_parcel, georef_query
        pin_ok = r.get("flag_confianza") in ("exacta", "geocodificada") and not self.generic_pin(r)
        x = {"direccion": r.get("direccion"), "superficie_m2": r.get("superficie_m2"),
             "frente_aviso_m": r.get("frente_m") if r.get("frente_fuente") == "aviso" else None,
             "fondo_aviso_m": r.get("fondo_m"),
             # the surface already corrected from the text is the lot's
             "superficie_es_cubierta": not r.get("superficie_aviso_m2") and surface_is_covered(r, r.get("superficie_m2")),
             "lat": r.get("lat_usada") if pin_ok else None, "lon": r.get("lon_usada") if pin_ok else None}
        q = georef_query(r)
        m = self.padron.match(x, self.georef.get(q) if q else None)
        self.states[m["estado"]] += 1
        zone = apply_parcel(r, m, locator.fot, self.c["cuota_min_zona"])
        if m["estado"] == "confirmada":
            _use_cadastre(r, {"frente": m["frente_catastro"], "superficie": m["superficie_catastro"],
                              "partidas": m["partidas"]})
        return zone

    def calc(self, r: dict, normativa: dict) -> None:
        """Fase 6, paso 3: the parcel calculator for each zone of a confirmed parcel (r["_calc"], zone row -> result).
        evaluate.py uses it only with parcela.calculadora; its summary goes to the row either way."""
        if not self.calculadora or r.get("ubicacion_catastral") != "confirmada" or not r.get("_idx"):
            return
        if r.get("cuotas_zona") and hasattr(self.calculadora, "corridor_zone"):
            # San Fernando 3.21: a lot that fronts the street of a commercial corridor is all in the corridor
            shares = [x.partition(":")[0] for x in r["cuotas_zona"].split(",") if x]
            try:
                hit = self.calculadora.corridor_zone(r["_idx"], shares)
            except Exception as e:                         # noqa: BLE001 - prorated as before
                self.minor.append(f"corredor {r['id']}: {type(e).__name__}: {e}")
                hit = None
            if hit:
                z, street = hit
                r.setdefault("alertas", []).append(
                    f"corredor_frentista (lote frentista a {street}: {z} en todo el lote en vez del prorrateo "
                    f"{r['cuotas_zona']}; delimitación por frente, Código 3.21)")
                r.update(cuotas_zona="", zona=z, zonas_candidatas=z, zona_fot_usado=z)
        out = {}
        for z in (r.get("zonas_candidatas") or "").split(","):
            for row in normativa.get(z, []):
                if row["zona"] not in out:
                    try:
                        # a listing of several parcels is already a unification (Ra premium, Art. 1.2.1.3)
                        res = self.calculadora.calc(r["_idx"], row["zona"], r["superficie_m2"], r.get("localidad") or "",
                                                    lots=len(r["_idx"]))
                    except Exception as e:                 # never stops the run: the zone's FOT is used instead
                        self.minor.append(f"calculadora {r['id']}: {type(e).__name__}: {e}")
                        res = None
                    if res:
                        out[row["zona"]] = res
                if row["zona"] not in r.get("_parc", {}):
                    # the minimum lot of the lot's radio or manzana (data/parcelamiento_<slug>.yaml)
                    try:
                        pz = self.calculadora.parcelamiento(r["_idx"], row["zona"])
                    except Exception as e:                 # noqa: BLE001 - the general minimum lot is used
                        self.minor.append(f"parcelamiento {r['id']}: {type(e).__name__}: {e}")
                        pz = None
                    if pz:
                        r.setdefault("_parc", {})[row["zona"]] = pz
        r["_calc"] = out
        if hasattr(self.calculadora, "is_corner"):          # Tigre, art. 53 I: a corner in two zones picks one
            try:
                r["_esquina"] = self.calculadora.is_corner(r["_idx"])
            except Exception as e:                         # noqa: BLE001 - taken as not a corner (prorated)
                self.minor.append(f"esquina {r['id']}: {type(e).__name__}: {e}")
        # the zone layer (Fase 0 vectorization) against the label the plan writes in that region: where a region holds
        # two labels the layer took one (Almirante Brown 644 was APP2 in the layer and APP1 on the plan)
        from shapely.ops import unary_union
        from .calculadora import map_label
        shown = self.calculadora.map_shows(unary_union([self.padron.parcels[i]["g"] for i in r["_idx"]]))
        if shown and r.get("zona") and map_label(r["zona"]) != shown.split(" radio")[0]:
            r.setdefault("alertas", []).append(
                f"zona_dudosa_en_plano (capa de zonas: {r['zona']}, rótulo del plano en esa región: {shown}, "
                "mirar el plano con tools/fase6_recorte_plano.py)")

    def health(self) -> dict:
        return {"portal": "catastro local (padrón ARBA)", "paginas_ok": 0, "avisos": self.states["confirmada"],
                "errores": [self.error] if self.error else [], "falla": bool(self.error),
                "avisos_menores": self.minor + [", ".join(f"{k} {v}" for k, v in self.states.most_common())]}


def process(items_by_portal: dict[str, list[dict]], cfg: dict, comps_history: list[dict] | None = None,
            health: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """Normalize, locate and evaluate every listing: (rows, this run's small-lot comparables).
    With productos.activo the cadastre's state is added to `health`; the dollar API's too, if it failed."""
    z, c, p = cfg["zonificacion"], cfg["criterio"], cfg["productos"]
    locator = Locator(cfg)
    gated = BarriosCerrados(cfg)
    locator.barrios_cerrados = gated if gated.on else None
    cadastre = Catastro(cfg) if p["activo"] else None
    parcels = _Parcels(cfg) if (cfg.get("parcela") or {}).get("activo") else None
    normalized, seen = [], set()
    for portal, items in items_by_portal.items():
        for item in items:
            r = normalize(MAPPERS[portal](item), cfg)
            if r["id"] in seen:                      # same posting found by two searches
                continue
            seen.add(r["id"])
            normalized.append(r)
    share_surface(normalized, cfg)                   # a lot corrected from one publication's text serves the others
    n_generic = mark_generic_pins(normalized, z)
    if n_generic:
        print(f"pines genéricos: {n_generic} avisos con un punto compartido por calles o barrios distintos")
    if parcels:
        parcels.prepare(normalized)
    comps, medians = [], {}
    if p["activo"]:                                  # small lots, before the surface prefilter drops them
        comps = comparables.collect(normalized, locator, cfg)
        medians = comparables.medians(comparables.merge(comps_history or [], comps, cfg), cfg)
        share_front(normalized, cfg)

    def place(r: dict) -> None:
        """Location, parcel and gated community of a listing that is still in."""
        if not r["motivo_descarte"]:
            loc = locator.locate(r)
            r["motivo_descarte"] = loc.pop("motivo_descarte", "")
            r.update(loc)
        if parcels and not r["motivo_descarte"]:
            parcels.apply(r, locator)
        if gated.on and not r["motivo_descarte"]:
            r["barrio_cerrado"] = gated.detect(r)
            r["_habilitado"] = gated.enabled_text(r)     # "macrolote", "apto multifamiliar"... ('' if it doesn't say)
        if p["activo"] and not r["motivo_descarte"]:
            r["localidad"] = locator.localidad(r)
            if parcels:
                parcels.calc(r, locator.normativa)
            # the old pin-only lookup, for lots the padrón couldn't confirm (never on a generic pin: it would
            # take any parcel of the right size there)
            if r.get("ubicacion_catastral") != "confirmada" and not (parcels and parcels.generic_pin(r)) and \
                    r.get("flag_confianza") in ("exacta", "geocodificada") and front_matters(r, locator.normativa, p):
                _use_cadastre(r, cadastre.lookup(r))

    for r in normalized:
        sup, price = r.get("superficie_m2"), r.get("precio_usd")
        if not r["motivo_descarte"] and sup < z["superficie_min_prefiltro"]:
            r["motivo_descarte"] = "superficie_menor_prefiltro"
        big = p["activo"] and not r["motivo_descarte"] and sup >= p["sup_min_gran_predio"]   # reported at any price
        if not r["motivo_descarte"] and r.get("lat") is None and not big and \
                price / (sup * z["fot_max"]) >= c["incidencia_casi_max_usd"]:
            # no pin and not a hit even in the best zone of the partido: skip geocoding
            r["motivo_descarte"] = "incidencia_alta_aun_con_fot_max"
        place(r)
    if z.get("pin_generico_republicacion"):
        # a listing on a generic pin takes the location of another publication of the same lot (Gonzalo, 24/12/2026)
        for r, twin in republished_at(normalized, confirmed=bool(parcels and parcels.padron)):
            if parcels and r.get("ubicacion_catastral"):
                parcels.states[r["ubicacion_catastral"]] -= 1          # counted again below
            for k in ("street_view_candidatas", "superficie_distinta_catastro"):
                r.pop(k, None)
            r.update(lat=twin["lat_usada"], lon=twin["lon_usada"], pin_generico=False, direccion_visibilidad="EXACT")
            r["alertas"].append(f"ubicada_por_otra_publicacion ({twin['id']}: misma calle, altura y superficie)")
            place(r)
    if p["activo"]:          # the parcel found for one publication of a lot serves the others (other pins)
        share_front([r for r in normalized if not r["motivo_descarte"]], cfg)
    rows = []
    for r in normalized:
        ev = evaluate(r, cfg, locator.normativa, medians)
        r["motivo_descarte"] = r["motivo_descarte"] or ev.pop("motivo_descarte", "")
        ev.pop("motivo_descarte", None)
        r.update(ev)
        if p["activo"] and r.get("zonas_candidatas"):
            r["flags"] = "; ".join(flags(r, locator.normativa, cfg))
        r["alertas"] = "; ".join(r["alertas"])
        rows.append(r)
    if parcels and parcels.calculadora and (cfg.get("englobamiento") or {}).get("activo"):
        try:
            eng = englobamiento.Englobador(parcels.padron, parcels.calculadora, locator.normativa, cfg)
            eng.add_ph_listings(normalized)
            n_pairs, n_nb = eng.listings(rows), eng.neighbours(rows)
            parcels.minor.append(f"englobamiento: {n_pairs} pares de avisos linderos, {n_nb} hits con un lindero que suma")
        except Exception as e:                            # noqa: BLE001 - never stops the run
            parcels.minor.append(f"englobamiento: {type(e).__name__}: {e}")
    if cadastre:
        cadastre.save()
        if health is not None:
            health.append(cadastre.health())
    if parcels and health is not None:
        health.append(parcels.health())
    if health is not None:
        health.extend(dollar_health(rows, cfg))
    return rows, comps


def summary(n_raw: int, rows: list[dict], health: list[dict], cfg: dict | None = None) -> str:
    res = Counter(r["resultado"] for r in rows)
    why = Counter(r["motivo_descarte"].split(" (")[0] for r in rows if r["resultado"] == "descartado")
    conf = Counter(r.get("flag_confianza") or "-" for r in rows if r.get("fot_usado") is not None)
    lines = []
    for h in health:
        state = "FALLA" if h["falla"] else "ok"
        lines.append(f"[{state}] {h['portal']}: {h['avisos']} avisos, {h['paginas_ok']} páginas"
                     + "".join(f"\n  ! {e}" for e in h["errores"])
                     + "".join(f"\n  · {w}" for w in h.get("avisos_menores") or []))
    lines += [f"Filas crudas: {n_raw} | avisos distintos (sin repetidos): {len(rows)}",
              f"Oportunidades: {res['oportunidad']} | casi: {res['casi']} | "
              + (f"grandes predios: {res['gran_predio']} | " if cfg and cfg["productos"]["activo"] else "")
              + f"descartados: {res['descartado']}",
              "Descartes por motivo:"]
    lines += [f"  {k:32} {v}" for k, v in why.most_common()]
    lines.append("Ubicación de los evaluados: " + ", ".join(f"{k}={v}" for k, v in conf.items()))
    if cfg and cfg["productos"]["activo"]:
        return "\n".join(lines + _summary_products(rows))

    def fmt(r):
        rep = f" | x{r['cantidad_publicaciones']}" if r.get("cantidad_publicaciones", 1) > 1 else ""
        return (f"[{r['resultado'].upper()}] {r['titulo'][:60]} | {r['direccion']} | USD {r['precio_usd']:,.0f} | "
                f"{r['superficie_m2']:.0f} m2 ({r['superficie_fuente']}) | {r['zona_fot_usado']} FOT {r['fot_usado']} "
                f"({r['fot_fuente']}) | {r['m2_construibles']} m2c | {r['incidencia_usd_m2']} USD/m2c | "
                f"{r['flag_confianza']}{rep} | {r['url']}")

    hits = [r for r in rows if r["resultado"] in ("oportunidad", "casi")]
    for kind in ("oportunidad", "casi"):
        lines += [fmt(r) for r in sorted((r for r in hits if r["resultado"] == kind and not address_unknown(r)),
                                         key=lambda r: r["incidencia_usd_m2"])]
    unknown = sorted((r for r in hits if address_unknown(r)), key=lambda r: r["incidencia_usd_m2"])
    if unknown:
        lines.append(f"--- SIN DIRECCIÓN — REVISAR ({len(unknown)}): el aviso no da la altura; "
                     "FOT = máximo de la calle/esquina o de la localidad ---")
        lines += [fmt(r) for r in unknown]
    return "\n".join(lines)


def _summary_products(rows: list[dict]) -> list[str]:
    evaluated = [r for r in rows if r.get("zonas_candidatas") and r.get("unidades_por_derecho") is not None]
    front = Counter(r.get("frente_fuente") or "desconocido" for r in evaluated)
    lines = [f"Frente del lote en los evaluados: catastro={front['catastro']}, aviso={front['aviso']}, "
             f"calculado={front['calculado']}, desconocido={front['desconocido']}"]
    states = Counter(r.get("ubicacion_catastral") for r in evaluated if r.get("ubicacion_catastral"))
    if states:
        lines.append("Parcela catastral en los evaluados: " + ", ".join(f"{k}={v}" for k, v in states.most_common()))

    def fmt(r):
        rep = f" | x{r['cantidad_publicaciones']}" if r.get("cantidad_publicaciones", 1) > 1 else ""
        frente = f"frente {r['frente_m']} m ({r['frente_fuente']})" if r.get("frente_m") else "frente ?"
        loteo = (f" | loteo {r['unidades_loteo']} u. ({lot_product(r)}, {r['zona_unidades']}) "
                 f"USD {r['usd_por_unidad_loteo']:,.0f}/u." if r.get("unidades_loteo") else "")
        ratio = f" ratio {r['ratio_compra_reventa']}" if r.get("ratio_compra_reventa") is not None else ""
        return (f"[{r['resultado'].upper()}: {r['via']}] {r['titulo'][:55]} | {r['direccion']} | "
                f"USD {r['precio_usd']:,.0f} | {r['superficie_m2']:.0f} m2 | {frente} | "
                f"{r['zona_fot_usado']} FOT {r['fot_usado']} -> {r['incidencia_usd_m2']} USD/m2c | "
                f"{r['unidades_por_derecho']} u. por derecho ({r['mejor_producto']}) / "
                f"{r['unidades_con_aprobacion']} con aprobación{loteo}{ratio} | {r['flag_confianza']}{rep} | "
                f"{r.get('flags') or ''} | {r['url']}")

    titles = {"multifamiliar": "OPORTUNIDADES MULTIFAMILIAR", "loteo_agrupadas": "OPORTUNIDADES LOTEO / AGRUPADAS",
              "gran_predio": "GRANDES PREDIOS (>= 3.000 m2, sin filtro de precio)", "casi": "CASI-OPORTUNIDADES",
              "sin_direccion": "SIN DIRECCIÓN — REVISAR (FOT y unidades de la zona más favorable de la calle o localidad)"}
    if states:               # Fase 6: hits without a confirmed parcel share the block
        titles["sin_direccion"] = ("SIN PARCELA CONFIRMADA O SIN DIRECCIÓN — REVISAR A MANO (FOT y unidades de la zona "
                                   "más favorable cerca del pin, de la calle o de la localidad)")
    for key, block in sections(rows).items():
        lines.append(f"--- {titles[key]} ({len(block)}) ---")
        lines += [fmt(r) for r in block]
    return lines


def download(cfg: dict, run_dir: Path) -> tuple[dict, list[dict]]:
    """Each portal on its own: if one fails, the rest still run."""
    items, health = {}, []
    jobs = {"zonaprop": lambda: fetch.fetch_zonaprop(cfg, run_dir),
            "mercadolibre": lambda: fetch.fetch_mercadolibre(cfg, run_dir, path(cfg["portales"]["mercadolibre"]["cache"]))}
    for portal, job in jobs.items():
        if not cfg["portales"][portal].get("habilitado", True):
            continue
        try:
            found, h = job()
            items[portal] = found
            health.append(h.as_dict())
        except Exception as e:                            # noqa: BLE001 - a portal must never stop the run
            health.append({"portal": portal, "paginas_ok": 0, "avisos": 0, "falla": True,
                           "errores": [f"{type(e).__name__}: {e}"]})
    (run_dir / "salud.json").write_text(json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8")
    return items, health


def write_final_health(run_dir: Path, health: list) -> None:
    """salud_final.json: the portals plus the services the evaluation used (ARBA, Ciudad 3D), for src/agenda.py."""
    (run_dir / "salud_final.json").write_text(json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8")


def finish(processed: list[dict], cfg: dict) -> list[dict]:
    """Merge the publications of the same property, add the expected profit and order: opportunities, casi, large
    lots; within each, the best profit per m2 first (rentabilidad.activo) or the lowest incidence."""
    rows = dedupe(processed, cfg)
    if (cfg.get("ranking") or {}).get("activo"):
        # Fase 6, paso 4: one list per product, venta - incidencia, without costs (rentabilidad.py not used)
        ranking.apply(rows, cfg)
        by_profit = False
    else:
        rentabilidad.apply_all(rows, cfg)
        by_profit = (cfg.get("rentabilidad") or {}).get("activo")
    rows.sort(key=lambda r: ({"oportunidad": 0, "casi": 1, "gran_predio": 2}.get(r["resultado"], 3), address_unknown(r),
                             rentabilidad.order_key(r) if by_profit else r.get("incidencia_usd_m2") or 1e9))
    return rows


def run(args) -> None:
    cfg = load_config(args.municipio)
    if getattr(args, "con_parcela", False):
        cfg.setdefault("parcela", {})["activo"] = True
    if getattr(args, "con_calculadora", False):
        cfg.setdefault("parcela", {})["calculadora"] = True
    if getattr(args, "con_ranking", False):
        cfg.setdefault("ranking", {})["activo"] = True
    if getattr(args, "con_englobamiento", False):
        cfg.setdefault("englobamiento", {})["activo"] = True
    m = cfg["municipio"]
    if m["en_prueba"] and not os.environ.get("MAIL_TO_OVERRIDE"):
        # a municipio in its trial weeks: the mail only to mail.para, or to the first address of MAIL_TO
        to = cfg["mail"].get("para") or re.split(r"[,;]", os.environ.get("MAIL_TO", ""))[0].strip()
        if to:
            os.environ["MAIL_TO_OVERRIDE"] = to
    if args.reusar:
        run_dir = args.reusar if args.reusar.is_absolute() else ROOT / args.reusar
        items = {p: fetch.load_raw(run_dir, p) for p in MAPPERS if (run_dir / f"raw_{p}.json").exists()}
        salud = run_dir / "salud.json"
        health = json.loads(salud.read_text(encoding="utf-8")) if salud.exists() else []
    else:
        base = ROOT / "runs" if m["slug"] == DEFAULT_MUNICIPIO else ROOT / "runs" / m["slug"]
        run_dir = base / datetime.now().strftime("%Y-%m-%d_%H%M")      # never overwrite a previous run
        run_dir.mkdir(parents=True, exist_ok=True)
        items, health = download(cfg, run_dir)
    if not cfg["sheet"].get("id"):                       # municipio without its own Sheet yet
        args.sin_sheet = True
    if m["motor"] == "caba":
        from .motor_caba import run_caba
        return run_caba(items, health, run_dir, cfg, args)
    history = []
    if cfg["productos"]["activo"] and not args.sin_sheet:
        try:
            from .store import read_comparables
            history = read_comparables(cfg)
        except Exception as e:                            # noqa: BLE001 - this week's small lots are still used
            print(f"No se pudo leer el historial de comparables de la Sheet: {e}")
    processed, comps = process(items, cfg, history, health)
    rows = finish(processed, cfg)
    out = run_dir / "resultado.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    n_raw = sum(len(v) for v in items.values())
    text = summary(n_raw, rows, health, cfg)
    (run_dir / "resumen.txt").write_text(text, encoding="utf-8")
    write_final_health(run_dir, health)
    print(text)
    print(f"\n-> {out}")

    changes = None
    if not args.sin_sheet:
        try:
            from .store import update_sheet
            changes = update_sheet(rows, health, n_raw, cfg, comps and comparables.merge(history, comps, cfg))
        except Exception as e:                            # noqa: BLE001 - the mail must still go out
            print(f"No se pudo actualizar la Sheet: {e}")
            changes = {"error_sheet": f"{type(e).__name__}: {e}"}
    if not args.sin_mail:
        from .notify import send_report
        send_report(rows, health, changes, n_raw, cfg)
    _opportunity_map(run_dir, cfg, copy=not args.reusar)


def _opportunity_map(run_dir: Path, cfg: dict, copy: bool) -> None:
    """Mapa de oportunidades (src/mapa.py, config `mapa`), after the mail so it never delays or blocks it. A failure
    is only noted in resumen.txt: the run already did its job."""
    from . import mapa
    if not mapa.enabled(cfg):
        return
    try:
        out = mapa.build(run_dir, cfg)
        note = f"mapa de oportunidades: {out.name}"
        if copy:
            dest = mapa.copy_out(out, run_dir, cfg)
            if dest:
                note += f" (copia en {dest})"
                print(f"mapa: copia en {dest}")
    except Exception as e:                                # noqa: BLE001 - never fails the run
        note = f"mapa de oportunidades: no se pudo generar ({type(e).__name__}: {e})"
        print(note)
    with open(run_dir / "resumen.txt", "a", encoding="utf-8") as fh:
        fh.write(f"\n{note}\n")


def _keep_awake() -> None:
    """Windows: don't let the PC go to sleep while the run is going (on 12/10/2026 it slept at 12:07 and the
    mail went out at night). Lasts until the process ends; no admin rights needed."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # CONTINUOUS | SYSTEM_REQUIRED
        except Exception as e:                            # noqa: BLE001 - never stop the run for this
            print(f"No se pudo impedir la suspensión de la PC: {e}")


def main():
    _keep_awake()
    ap = argparse.ArgumentParser()
    ap.add_argument("--reusar", type=Path, help="carpeta de una corrida previa (raw_<portal>.json)")
    ap.add_argument("--sin-sheet", action="store_true", help="no escribir la Google Sheet")
    ap.add_argument("--sin-mail", action="store_true", help="no mandar el mail")
    ap.add_argument("--mail-a", help="mandar el mail solo a esta dirección (pruebas)")
    ap.add_argument("--municipio", default=None, help="slug de municipios/<slug>/ (por defecto san_isidro)")
    ap.add_argument("--con-parcela", action="store_true",
                    help="Fase 6: zona de la parcela catastral (parcela.activo) solo para esta corrida")
    ap.add_argument("--con-ranking", action="store_true",
                    help="Fase 6: ranking por producto sin costos (ranking.activo) solo para esta corrida")
    ap.add_argument("--con-englobamiento", action="store_true",
                    help="Fase 6: englobamiento (englobamiento.activo) solo para esta corrida")
    ap.add_argument("--con-calculadora", action="store_true",
                    help="Fase 6: m2 de la calculadora por parcela (parcela.calculadora) solo para esta corrida")
    args = ap.parse_args()
    if args.mail_a:
        os.environ["MAIL_TO_OVERRIDE"] = args.mail_a
    try:
        run(args)
    except Exception:                                     # noqa: BLE001 - always try to warn by mail
        tb = traceback.format_exc()
        print(tb)
        if not args.sin_mail:
            from .notify import send_error
            send_error(tb, load_config(args.municipio))
        raise


if __name__ == "__main__":
    main()
