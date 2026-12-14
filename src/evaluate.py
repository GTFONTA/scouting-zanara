"""Buildable m2, incidence, units per product and classification (rules in CLAUDE.md, thresholds in config.yaml).

productos.activo in config.yaml switches between:
  false  Fase 2 rule: m2 construibles = superficie x FOT; oportunidad if m2 > min and incidencia < max.
  true   Fase 4: the listing is valued by the products ZANARA develops, with the formulas of the Excel's
         'Calculadora' (docs/Zonificacion_San_Isidro_COU2022_v2.xlsx):
           by right       lotes con frente propio, agrupadas a la calle, multifamiliar
           with approval  loteo con calle interna, agrupadas con acceso común (O.T.), Urbanización Especial
         and it qualifies through one or more vías, each in the most favorable zone near the point:
           multifamiliar    incidencia on the highest FOT among the zones that allow multifamiliar
           loteo_agrupadas  lots or houses by right (not flats), priced per unit against a small lot of the
                            same localidad, or of the partido if the localidad has too few (comparables.py)
           gran_predio      >= 3.000 m2 in a zone with housing, always reported
"""

import math

from . import alturas, entorno
from .calculadora import summary as calc_summary
from .comparables import PARTIDO
from .flags import INDUSTRIAL

NO_HOUSING = "Sin vivienda como producto"
PRODUCTS = ("lotes_frente_propio", "lotes_calle_interna", "agrupadas_calle", "agrupadas_acceso_comun",
            "multifamiliar_unidades", "ue_unidades")
BY_RIGHT = ("multifamiliar_unidades", "agrupadas_calle", "lotes_frente_propio")      # ties: first wins
WITH_APPROVAL = ("ue_unidades", "agrupadas_acceso_comun", "lotes_calle_interna")
LOTS = ("agrupadas_calle", "lotes_frente_propio")                                  # houses or lots, by right
PRODUCT_NAMES = {"multifamiliar_unidades": "multifamiliar", "agrupadas_calle": "agrupadas a la calle",
                 "lotes_frente_propio": "lotes con frente propio", "ue_unidades": "urbanización especial",
                 "agrupadas_acceso_comun": "agrupadas con acceso común", "lotes_calle_interna": "loteo con calle interna"}


def address_unknown(r: dict) -> bool:
    """Hits located only by street or barrio go to their own block (mail, Sheet), below the located ones.
    With parcela.activo (Fase 6), so does every hit whose cadastral parcel couldn't be confirmed (Gonzalo,
    28/11/2026: a hit in the main lists needs its parcel)."""
    if r.get("ubicacion_catastral") and r["ubicacion_catastral"] != "confirmada":
        return True
    return r.get("flag_confianza") == "aproximada_barrio"


def sections(rows: list[dict], by_profit: bool = False) -> dict[str, list[dict]]:
    """Fase 4 blocks, in the mail's order. A listing appears once: multifamiliar before loteo, and a large lot
    that is already an opportunity stays in its opportunity block. by_profit (rentabilidad.activo): every block
    ordered by the expected profit per m2 instead."""
    if by_profit:
        from .rentabilidad import order_key
        return {k: sorted(v, key=order_key) for k, v in sections(rows).items()}
    shown = [r for r in rows if r["resultado"] in ("oportunidad", "casi", "gran_predio")]
    located = [r for r in shown if not address_unknown(r)]
    opp = [r for r in located if r["resultado"] == "oportunidad"]
    per_unit = lambda r: r.get("usd_por_unidad_derecho") or 1e12                    # noqa: E731
    per_lot = lambda r: r.get("usd_por_unidad_loteo") or 1e12                       # noqa: E731
    return {
        "multifamiliar": sorted((r for r in opp if "multifamiliar" in r["via"]), key=lambda r: r["incidencia_usd_m2"]),
        "loteo_agrupadas": sorted((r for r in opp if "multifamiliar" not in r["via"]), key=per_lot),
        "gran_predio": sorted((r for r in located if r.get("gran_predio") and r["resultado"] != "oportunidad"),
                              key=lambda r: -r["superficie_m2"]),
        "casi": sorted((r for r in located if r["resultado"] == "casi" and not r.get("gran_predio")), key=per_unit),
        "sin_direccion": sorted((r for r in shown if address_unknown(r)), key=per_unit),
    }


def evaluate(r: dict, cfg: dict, normativa: dict | None = None, medians: dict | None = None) -> dict:
    if cfg["productos"]["activo"]:
        return _evaluate_products(r, cfg, normativa, medians or {})
    return _evaluate_fot(r, cfg)


def _evaluate_fot(r: dict, cfg: dict) -> dict:
    c = cfg["criterio"]
    out = {"m2_construibles": None, "incidencia_usd_m2": None, "resultado": "descartado"}
    if r.get("motivo_descarte"):
        return out
    sup, fot, price = r.get("superficie_m2"), r.get("fot_usado"), r.get("precio_usd")
    if sup is not None and sup < cfg["zonificacion"]["superficie_min_prefiltro"]:
        out["motivo_descarte"] = "superficie_menor_prefiltro"
        return out
    if fot == 0:
        out["motivo_descarte"] = "fot_cero"
        return out
    m2 = sup * fot
    inc = price / m2
    out["m2_construibles"] = round(m2)
    out["incidencia_usd_m2"] = round(inc, 1)
    if m2 > c["m2_construibles_min"] and inc < c["incidencia_max_usd"]:
        out["resultado"] = "oportunidad"
    elif m2 > c["m2_construibles_min"] and inc < c["incidencia_casi_max_usd"]:
        out["resultado"] = "casi"
    else:
        out["motivo_descarte"] = "m2_insuficientes" if m2 <= c["m2_construibles_min"] else "incidencia_alta"
    return out


# ---------------------------------------------------------------- Fase 4: products

def _f(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def _floor(x: float) -> int:
    return math.floor(x + 1e-9)          # every partial result is rounded down (INT of the Excel)


def multifamiliar(zone: dict, s: float, p: dict) -> str:
    """'Sí' / 'Condicional' / 'No' of the zone for this lot: some zones admit it only above a lot size
    (productos.multifamiliar_sup_min, e.g. Tigre R4 from 1.000 m2)."""
    min_area = (p.get("multifamiliar_sup_min") or {}).get(zone["zona"])
    return "No" if min_area and s < min_area else zone["multifamiliar"]


def houses_cap(steps: str, s: float) -> int | None:
    """Houses one lot takes by its surface (casas_por_lote "400:2;550:3;700:", San Fernando Código 3.5.6.7): the n of
    the largest area the lot exceeds, None = no cap (the density decides), 1 below the first."""
    cap = 1
    for step in steps.split(";"):
        area, _, n = step.partition(":")
        if s > float(area):
            cap = int(n) if n.strip() else None
    return cap


def special_houses(spec: str, density: float, s: float, front: float | None, p: dict) -> int | None:
    """Houses in a row on one existing lot (casas_especiales, Vicente López C.O.U. 4.3.4.14 and 4.3.7.1): `base` on
    the first `base_m2` m2 and the density x (1 + premio) / people per unit on the rest, up to `max`; None if the lot
    is under frente_min x fondo_min (an unknown front only needs the surface: never lose a hit)."""
    k = {a: float(b) for a, _, b in (x.partition("=") for x in spec.split(";")) if b}
    if s < k["frente_min"] * k["fondo_min"] or (front and (front < k["frente_min"] or s / front < k["fondo_min"])):
        return None
    extra = _floor((s - k["base_m2"]) * density * (1 + k.get("premio", 0)) / 10000 / p["personas_por_unidad"])
    return int(min(k["max"], k["base"] + max(0, extra)))


def u13_row(x: dict, s: float, p: dict) -> dict | None:
    """Row of the U13 urbanization (Vicente López, C.O.U. 7.11.13) for this lot: FOT and density by formula on the net
    lot (gross minus the cesión), or None outside the size range (productos.formula_u13)."""
    k = p.get("formula_u13")
    if not k or not k["sup_min"] <= s <= k["sup_max"]:
        return None

    def val(a, b, cap):
        return min(cap, a + max(0.0, s - k["base"]) * b / 10000)
    net = 1 - val(*k["cesion_pct"]) / 100
    fot, dens = val(*k["fot"]) * net, val(*k["densidad"]) * net
    return {**x, "fot": f"{fot:.3f}", "densidad_neta": f"{dens:.0f}",
            "notas": f"{x.get('notas', '')} | este lote: FOT {fot:.2f} y {dens:.0f} hab/ha sobre el bruto "
                     f"(cesión {100 * (1 - net):.1f}%)"}


def density_boost(zone: dict, s: float, front: float | None, p: dict) -> float:
    """Premios raise the density in the same % as the FOT where the code says so (San Fernando, Código 3.20.4:
    productos.premio_ley_8912.densidad): fot_max / fot when the premios are feasible on this lot, else 1."""
    if not (p.get("premio_ley_8912") or {}).get("densidad") or not premio_factible(zone, s, front, p):
        return 1.0
    return _f(zone["fot_max"]) / _f(zone["fot"]) if _f(zone["fot"]) else 1.0


def units(zone: dict, s: float, front: float | None, p: dict) -> dict:
    """Units of each product for one row of normativa_zonas.csv. None = the zone doesn't allow that product.
    Unknown front: surface only (never lose an opportunity; the Excel shows 'sin frente' instead)."""
    out = dict.fromkeys(PRODUCTS)
    out["requiere_cloaca"] = False
    if zone["regla_unidades"] != NO_HOUSING:
        lot_area, lot_width = _f(zone["subdiv_sup_min"]), _f(zone["subdiv_ancho_min"])
        unit_area, unit_width = _f(zone["m2_terreno_por_unidad"]), _f(zone["ancho_min_unidad"])
        boost = density_boost(zone, s, front, p)
        if lot_area and lot_width:
            out["lotes_frente_propio"] = _floor(s / lot_area) if front is None else \
                min(_floor(s / lot_area), _floor(front / lot_width))
        if lot_area and s >= p["sup_min_loteo_calle"]:
            out["lotes_calle_interna"] = _floor(s * (1 - p["pct_calle"]) / lot_area)
        steps = zone.get("casas_por_lote") or ""
        if steps and unit_area:  # San Fernando (Gonzalo, 26/11/2026): houses on the lot by right, by its surface and
            by_density = _floor(s * boost / unit_area)                      # the density (Código 3.5.6.7, 3.9.1.13)
            cap = houses_cap(steps, s)
            out["agrupadas_calle"] = by_density if cap is None else min(cap, by_density)
        elif unit_area and unit_width:
            out["agrupadas_calle"] = _floor(s / unit_area) if front is None else \
                min(_floor(s / unit_area), _floor(front / unit_width))
        special = zone.get("casas_especiales") or ""
        n = special_houses(special, _f(zone["densidad_neta"]) or 0, s, front, p) if special else None
        if n and n > (out["agrupadas_calle"] or 0):      # Vicente López: vivienda multifamiliar especial (R2)
            out["agrupadas_calle"], out["m2_por_casa"] = n, s / n
        if unit_area:            # Tigre, Código art. 71: a condominium of houses needs 400 m2 per house with water and
            common = _f(zone.get("m2_unidad_acceso_comun")) or \
                max(unit_area, p.get("m2_min_agrupadas_acceso_comun") or 0)  # sewers (Gonzalo, 24/11/2026)
            out["agrupadas_acceso_comun"] = _floor(s / common)
        if multifamiliar(zone, s, p) == "Sí":
            potential, net = _f(zone["densidad_neta_potencial"]), _f(zone["densidad_neta"])
            if "N = sup/" in zone["regla_unidades"] and unit_area:          # Rm4: N = sup/150 even multifamiliar
                out["multifamiliar_unidades"] = _floor(s / unit_area)
            elif potential or net:
                out["multifamiliar_unidades"] = _floor((potential or net) * boost * s / 10000 /
                                                       p["personas_por_unidad"])
                out["requiere_cloaca"] = bool(potential)                   # potential density needs sewers
            elif unit_area:
                out["multifamiliar_unidades"] = _floor(s / unit_area)
        ue = _f(zone["densidad_ue"])
        if ue and s >= p["sup_min_ue"]:
            out["ue_unidades"] = _floor(ue * s / 10000 / p["personas_por_unidad"])
    out["unidades_por_derecho"] = max(out[k] or 0 for k in BY_RIGHT)
    out["unidades_con_aprobacion"] = max([out["unidades_por_derecho"]] + [out[k] or 0 for k in WITH_APPROVAL])
    return out


def best_product(u: dict) -> str:
    if u["unidades_por_derecho"]:
        return PRODUCT_NAMES[max(BY_RIGHT, key=lambda k: u[k] or 0)]
    if u["unidades_con_aprobacion"]:
        return PRODUCT_NAMES[max(WITH_APPROVAL, key=lambda k: u[k] or 0)] + " (con aprobación)"
    return ""


def premio_factible(zone: dict, s: float, front: float | None, p: dict) -> bool:
    """Premios of Art. 47 Ley 8912 (fot_max of the zone, flag premio_ley_8912) count when the lot is big enough to
    earn them (wide lot, free perimeter, setbacks): surface >= N minimum lots and, if the front is known, front >=
    N minimum fronts (productos.premio_ley_8912.parcelas_min; without that key premios never count)."""
    n = (p.get("premio_ley_8912") or {}).get("parcelas_min")
    if not n or "premio_ley_8912" not in zone["flags"] or not _f(zone["fot_max"]):
        return False
    lot_area, lot_width = _f(zone["subdiv_sup_min"]), _f(zone["subdiv_ancho_min"])
    return (not lot_area or s >= n * lot_area) and (front is None or not lot_width or front >= n * lot_width)


def _fot_multi(zone: dict, s: float = 0, front: float | None = None, p: dict | None = None) -> float | None:
    """FOT for multifamiliar. Where the maximum only needs sewers (Rma5, Cma4: flag requiere_cloaca_para_max) the
    maximum is used, like the potential density, and the listing carries that flag. Same with feasible premios of
    the Ley 8912 (Tigre)."""
    use_max = "requiere_cloaca_para_max" in zone["flags"] or premio_factible(zone, s, front, p or {})
    return _f(zone["fot_max" if use_max else "fot"]) or _f(zone["fot"])


def fos_by_setbacks(zone: dict, s: float, front: float | None) -> float | None:
    """FOS the setbacks of the zone sheet leave on this lot (Tigre, Gonzalo 24/11/2026), or None if unknown (no front,
    or the zone has no setbacks in normativa_zonas.csv). Rear: (depth - base) / 2, at least 3 m and at most 15 m in
    residential zones / 20 m elsewhere (Código, art. 46), down to retiro_fondo_min where the sheet lets the building
    take the rear setback to complete the FOS. Side: retiro_bilateral on each side, or max(min, % of the width) on one
    side for lots wider than 11 m."""
    base, ahead = _f(zone.get("retiro_fondo_base")), _f(zone.get("retiro_frente"))
    if not front or not s or base is None or ahead is None:
        return None
    depth = s / front
    rear = min(max(3.0, (depth - base) / 2), 15.0 if zone["zona"].startswith("R") else 20.0)
    if _f(zone.get("retiro_fondo_min")) is not None:
        rear = min(rear, _f(zone["retiro_fondo_min"]))
    both, share, least = _f(zone.get("retiro_bilateral")), _f(zone.get("retiro_lateral_pct")), _f(zone.get("retiro_lateral_min"))
    side = 2 * both if both else max(least or 0, share / 100 * front) if share and front > 11 else 0.0
    return max(0.0, front - side) * max(0.0, depth - ahead - rear) / s


def _caps(zone: dict, fot: float, r: dict, cfg: dict, s: float | None = None,
          front: float | None = None, lower: bool = True) -> tuple[float, list[str], bool]:
    """(FOT that can really be built, why it is lower than the zone's, multifamiliar forbidden by the sector).
      height   zonificacion.alturas_yaml (Tigre, Ord. 4448/26): FOS x (N + 1) levels of "PB + N", where the FOS is the
               effective one (Gonzalo, 24/11/2026): at most 1 - the absorbent share the sector demands (art. 12 g)
               and what the zone's setbacks leave; and N at most what the width of the street allows (art. 12 k:
               productos.art_12k)
      density  productos.m2_por_habitante (Tigre, Gonzalo 19/11/2026: 30; San Fernando 26/11/2026): inhabitants
               of the zone's density (with sewers if it has a potential one; raised by feasible premios where
               productos.premio_ley_8912.densidad) x m2 per inhabitant
    Without those keys (San Isidro) the FOT doesn't change. lower False (the parcel calculator of Tigre already
    applied height, setbacks and density on the real lot): only the sector's prohibitions and warnings."""
    limits, forbidden = [], False
    if not lower:
        heights = alturas.for_config(cfg)
        lat, lon = r.get("lat_usada") or r.get("lat"), r.get("lon_usada") or r.get("lon")
        cap = heights.cap(zone["zona"], r.get("localidad"), lat, lon) if heights else None
        if cap:
            alerts = r.setdefault("alertas", [])
            if cap["condiciones"]:
                alerts.append(f"condiciones_ord_4448 ({cap['condiciones']})")
            if cap["sin_multifamiliar"]:
                alerts.append(f"multifamiliar_prohibido_ord_4448 ({cap['fuente']})")
            return fot, limits, cap["sin_multifamiliar"]
        return fot, limits, False
    lat, lon = r.get("lat_usada") or r.get("lat"), r.get("lon_usada") or r.get("lon")
    heights = alturas.for_config(cfg)
    cap = heights.cap(zone["zona"], r.get("localidad"), lat, lon) if heights else None
    alerts, extra = r.setdefault("alertas", []), r.setdefault("flags_extra", [])
    if cap:
        forbidden = cap["sin_multifamiliar"]
        fos = _f(zone["fos"])
        fos_eff, why = fos, []
        if fos and cap.get("fas") and 1 - cap["fas"] < fos_eff:
            fos_eff = 1 - cap["fas"]
            why.append(f"{cap['fas']:.0%} absorbente")
        by_setbacks = fos_by_setbacks(zone, s, front)
        if fos and by_setbacks is not None and by_setbacks < fos_eff:
            fos_eff = by_setbacks
            why.append("retiros de la zona")
        if fos_eff is not None:
            r["fos_efectivo"] = round(fos_eff, 2)
        pb, k12 = cap["pb"], cfg["productos"].get("art_12k")
        env = entorno.for_config(cfg) if k12 else None
        if env:
            street_pb, kind = env.street_cap(lat, lon)
            if street_pb is not None and street_pb < pb:
                pb = street_pb
                extra.append("art_12k_ancho_de_calle")
                alerts.append(f"art_12k_ancho_de_calle ({kind}: PB+{street_pb} en vez de PB+{cap['pb']})")
            if cap["pb"] >= k12["pb_escalonamiento_min"]:
                d = env.avenue_m(lat, lon)
                if d is None or d > 50:
                    extra.append("art_12k_lejos_de_avenida")
                    alerts.append("art_12k_lejos_de_avenida (" + (f"{d:.0f} m" if d is not None else "más de 200 m")
                                  + " de la avenida: entre 50 y 100 m rige una altura intermedia y a más de 100 m la "
                                    "mínima del sector)")
        by_height = fos_eff * (pb + 1) if fos_eff else None
        if by_height and by_height < fot:
            fot = by_height
            used = f"FOS {fos_eff:.2f} ({', '.join(why)})" if why else f"FOS {fos:g}"
            limits.append(f"altura Ord. 4448 PB+{pb} ({cap['fuente']}): {used} x {pb + 1} niveles")
        if cap["aviso"]:
            alerts.append(cap["aviso"])
        if cap["condiciones"]:
            alerts.append(f"condiciones_ord_4448 ({cap['condiciones']})")
        if forbidden:
            alerts.append(f"multifamiliar_prohibido_ord_4448 ({cap['fuente']})")
    per_person = cfg["productos"].get("m2_por_habitante")
    density = (_f(zone["densidad_neta_potencial"]) or _f(zone["densidad_neta"]) or 0) * \
        density_boost(zone, s or 0, front, cfg["productos"])
    if per_person and density and density * per_person / 10000 < fot:
        fot = density * per_person / 10000
        limits.append(f"densidad {density:g} hab/ha x {per_person:g} m2/hab")
    return fot, limits, forbidden


def _lots(u: dict) -> int:
    return max(u[k] or 0 for k in LOTS)


def _lots_approval(u: dict) -> int:
    return max([_lots(u)] + [u[k] or 0 for k in WITH_APPROVAL])


def zone_shares(r: dict) -> dict[str, float]:
    """Share of the parcel in each zone (padron.apply_parcel, 'Rm1:0.750,Cma1:0.250'); {} if one zone or unknown."""
    out = {}
    for item in (r.get("cuotas_zona") or "").split(","):
        z, _, sh = item.partition(":")
        if z and sh:
            out[z] = float(sh)
    return out if len(out) > 1 else {}


def _per_zone(pairs: list, shares: dict, key) -> dict:
    """The best (row, units) of each zone of the parcel, by `key`."""
    best = {}
    for x, u in pairs:
        z = x.get("_cand", x["zona"])
        if z in shares and (z not in best or key((x, u)) > key(best[z])):
            best[z] = (x, u)
    return best


def _prorate_units(best: dict, shares: dict) -> dict:
    """Units of the whole parcel when each zone only counts on its share (C.O.U. 1.2.2.7 D, reglamentación 12):
    the units of the zone's row for the whole parcel x its share, rounded down; None if no zone allows the product.
    Scaling the whole-parcel units keeps the size thresholds (5.000 m2 calle interna, 1 ha UE) on the whole parcel."""
    dominant = max(best, key=lambda z: shares[z])
    out = dict(best[dominant][1])
    for k in PRODUCTS:
        vals = [(u[k], shares[z]) for z, (_, u) in best.items() if u[k] is not None]
        out[k] = sum(_floor(v * sh) for v, sh in vals) if vals else None
    out["unidades_por_derecho"] = max(out[k] or 0 for k in BY_RIGHT)
    out["unidades_con_aprobacion"] = max([out["unidades_por_derecho"]] + [out[k] or 0 for k in WITH_APPROVAL])
    return out


def front_matters(r: dict, normativa: dict, p: dict) -> bool:
    """A nearby zone counts lots or houses and the surface alone gives enough of them: the front can decide."""
    rows = [row for z in (r.get("zonas_candidatas") or "").split(",") if z for row in normativa.get(z, [])]
    return any(_lots(units(x, r["superficie_m2"], None, p)) >= p["unidades_min"] for x in rows)


def lot_product(r: dict) -> str:
    """Houses or lots: the product behind unidades_loteo."""
    if (r.get("agrupadas_calle") or 0) >= (r.get("lotes_frente_propio") or 0):
        return PRODUCT_NAMES["agrupadas_calle"]
    return PRODUCT_NAMES["lotes_frente_propio"]


def _evaluate_products(r: dict, cfg: dict, normativa: dict, medians: dict) -> dict:
    c, p = cfg["criterio"], cfg["productos"]
    out = {"m2_construibles": None, "incidencia_usd_m2": None, "resultado": "descartado", "via": ""}
    if r.get("motivo_descarte"):
        return out
    s, price, front = r["superficie_m2"], r["precio_usd"], r.get("frente_m")
    if s < cfg["zonificacion"]["superficie_min_prefiltro"]:
        out["motivo_descarte"] = "superficie_menor_prefiltro"
        return out
    # barrio cerrado (Gonzalo, 12/12/2026): the lot only serves for one house, unless the listing says explicitly that
    # it is a macrolote or enabled for multifamiliar (src/barrios_cerrados.py)
    enabled = r.get("_habilitado") or ""
    if r.get("barrio_cerrado"):
        if not enabled:
            out["motivo_descarte"] = "barrio_cerrado_unifamiliar"
            return out
        r.setdefault("flags_extra", []).append("barrio_cerrado_habilitado")
        r.setdefault("alertas", []).append(f"barrio_cerrado_habilitado ({r['barrio_cerrado']}; el aviso dice "
                                           f"\"{enabled}\": verificar el reglamento del barrio)")
    # _cand: the zone name of the plan the row came from (Ca1C of the plan is the Ca1-AC row), for the parcel shares
    rows = [{**row, "_cand": z} for z in (r.get("zonas_candidatas") or "").split(",") if z for row in normativa.get(z, [])]
    lat, lon = r.get("lat_usada") or r.get("lat"), r.get("lon_usada") or r.get("lon")
    heights = alturas.for_config(cfg)

    def in_sector(x: dict) -> bool:
        """Rows valid only inside a sector of the Ord. 4448 with height (Tigre R1a / R3b, Gonzalo 24/11/2026)."""
        if "solo_en_sector_4448" not in x["flags"]:
            return True
        cap = heights.cap(x["zona"], r.get("localidad"), lat, lon) if heights else None
        return bool(cap and cap["en_poligono"] and not cap["sin_multifamiliar"] and cap["pb"] >= 3)
    outside = [x for x in rows if not in_sector(x)]
    rows = [x for x in rows if in_sector(x)]
    if not rows and outside and enabled:
        # Tigre R1a / R3b outside the 4448 sectors (UrbaSIG: barrio cerrado) whose listing says it is enabled for more
        # than one house: evaluated with the planilla R1 / R3 instead of discarded (Gonzalo, 12/12/2026)
        rows = outside
        if "barrio_cerrado_habilitado" not in r.setdefault("flags_extra", []):
            r["flags_extra"].append("barrio_cerrado_habilitado")
        r.setdefault("alertas", []).append(f"zona_de_barrio_cerrado_habilitada ({', '.join(x['zona'] for x in outside)} "
                                           f"fuera de los sectores de la Ord. 4448; el aviso dice \"{enabled}\": "
                                           "verificar el reglamento del barrio)")
    # Vicente López (Gonzalo, 30/11/2026): the U14 rows only for sheds, the U13 row by its formula and size range
    shed = r.get("tipologia") == "galpon" or \
        (r.get("tipologia") != "casa" and bool(INDUSTRIAL.search(r.get("titulo") or "")))
    rows = [x for x in rows if shed or "solo_galpon" not in x["flags"]]
    rows = [y for y in (u13_row(x, s, p) if "formula_u13" in x["flags"] else x for x in rows) if y]
    # Fase 6: the minimum lot the zone sheet fixes for the parcel's radio or manzana (calculadora.parcelamiento), with
    # parcela.calculadora; in the "1 per minimum lot" zones (Art. 1.2.1.14 inc. 3) it also sets the grouped houses
    parc = (r.get("_parc") or {}) if (cfg.get("parcela") or {}).get("calculadora") else {}

    def with_parc(x: dict) -> dict:
        pz = parc.get(x["zona"])
        if not pz:
            return x
        for w in pz.get("avisos") or []:
            if w not in r.setdefault("alertas", []):
                r["alertas"].append(w)
        note = f"parcela_minima ({pz.get('nota')})"
        if pz.get("nota") and note not in r.setdefault("alertas", []):
            r["alertas"].append(note)
        if pz.get("ot"):
            return {**x, "subdiv_sup_min": "", "subdiv_ancho_min": ""}
        if not pz.get("sup"):
            return x
        y = {**x, "subdiv_sup_min": pz["sup"], "subdiv_ancho_min": pz["ancho"] or x["subdiv_ancho_min"]}
        if "por parcela mínima" in (x.get("regla_unidades") or ""):
            y.update(m2_terreno_por_unidad=pz["sup"], ancho_min_unidad=pz["ancho"] or x["ancho_min_unidad"])
        return y
    rows = [with_parc(x) for x in rows]
    if not rows:
        out["motivo_descarte"] = "zona_sin_normativa"
        return out
    extra = r.setdefault("flags_extra", [])
    total = s
    sirga, env = p.get("sirga"), entorno.for_config(cfg)
    water = env.water_m(lat, lon) if sirga and env else None
    if water:        # camino de sirga (Gonzalo, 24/11/2026): the 15 m strip along the bank is not usable
        strip = min(sirga["ancho_m"] * (front or math.sqrt(s)), sirga["descuento_max"] * s)
        s = total - strip
        out["superficie_util_m2"] = round(s)
        extra.append("camino_de_sirga")
        r.setdefault("alertas", []).append(
            f"camino_de_sirga ({water[1]} a {water[0]:.0f} m del punto: se descuentan {strip:.0f} m2 de la franja de "
            f"{sirga['ancho_m']:g} m desde la ribera; verificar si el lote es frentista)")
    housing = [x for x in rows if x["regla_unidades"] != NO_HOUSING]
    evals = [(x, units(x, s, front, p)) for x in rows]
    hits, near = [], []

    # Fase 6, paso 3: the parcel calculator (calculadora.py, main._Parcels.calc), per zone row. With
    # parcela.calculadora its m2 replace the zone's FOT (envelope on the real lot, alternatives that need a wide lot
    # or a given street); a zone whose multifamiliar alternatives the lot doesn't meet is only a near miss
    calc = r.get("_calc") or {}
    use_calc = bool(calc) and bool((cfg.get("parcela") or {}).get("calculadora"))

    def fm(x: dict) -> float | None:
        res = calc.get(x["zona"]) if use_calc else None
        return res["fot_efectivo"] if res and res["permitido"] and res["fot_efectivo"] else _fot_multi(x, s, front, p)

    def mf(x: dict) -> str:
        status, res = multifamiliar(x, s, p), (calc.get(x["zona"]) if use_calc else None)
        if res is None or status == "No":
            return status
        if status == "Condicional":          # only an alternative of the code that enables it (Cm1 on Av. Ader)
            return "Sí" if res["permitido"] and res.get("habilita") else "Condicional"
        return "Sí" if res["permitido"] else "Condicional"

    # vía multifamiliar: highest FOT among the nearby zones that allow it (Condicional: at most a near miss)
    multi = [(x, u) for x, u in evals if mf(x) == "Sí" and fm(x)] or \
            [(x, u) for x, u in evals if mf(x) == "Condicional" and fm(x)]
    per_person = p.get("m2_por_habitante")

    def usable(x: dict) -> float:
        """FOT that the density leaves (productos.m2_por_habitante), to pick the zone: a higher FOT whose density can't
        fill it loses against a lower one that can (Vicente López, 30/11/2026: a shed in R2 is worth more as U14)."""
        f = fm(x)
        dens = (_f(x["densidad_neta_potencial"]) or _f(x["densidad_neta"]) or 0) * density_boost(x, s, front, p)
        return min(f, dens * per_person / 10000) if per_person and dens and not use_calc else f
    zm, um = max(multi, key=lambda t: (usable(t[0]), fm(t[0]))) if multi else (None, None)
    shares = zone_shares(r)
    dz = p.get("dos_zonas") or {}
    if shares and dz.get("esquina_elige") and r.get("_esquina"):
        # Tigre, Código art. 53 I: a corner with two zones may adopt either of them for the whole parcel
        r.setdefault("alertas", []).append(f"esquina_en_dos_zonas ({', '.join(f'{z} {v:.0%}' for z, v in shares.items())}: "
                                           f"se adopta la más favorable en todo el lote, {dz['esquina_elige']})")
        shares = {}
    split = None
    if zm and shares:
        # confirmed parcel in two or more zones (Fase 6): no choosing the best one. C.O.U. 1.1.2.3: FOT prorated by
        # the area in each zone; 1.2.2.7 D (and its reglamentación 12): multifamiliar only on the part of the zone
        # that allows it, with that zone's FOT. The whole-parcel reading (1.2.2.7 B: an intermediate lot may take the
        # less restrictive use on its whole buildable area) is kept only as a near miss
        best_m = _per_zone(multi, shares, lambda t: fm(t[0]))
        fot_part = sum(shares[z] * fm(x) for z, (x, _) in best_m.items())
        others = {z: max((_f(x["fot"]) or 0 for x, _ in evals if x.get("_cand") == z), default=0)
                  for z in shares if z not in best_m}
        fot_whole = fot_part + sum(shares[z] * f for z, f in others.items())
        um = _prorate_units(best_m, shares)
        zm = best_m[max(best_m, key=lambda z: shares[z])][0]
        # the best zone on the whole lot: what rules if the lot is frentista to an avenue whose zone governs all its
        # frentista lots (Art. 2.1.2) and the vectorized plan cut it short
        zb = max((x for x, _ in best_m.values()), key=lambda x: fm(x))
        split = (fot_part, fot_whole, fm(zb), zb["zona"])
        detail = " + ".join(f"{z} {shares[z]:.0%} x FOT {fm(x):g}" for z, (x, _) in best_m.items())
        rest = f"; sin multifamiliar: {', '.join(f'{z} {shares[z]:.0%}' for z in others)}" if others else ""
        r.setdefault("alertas", []).append(
            f"predio_en_dos_zonas_prorrateado ({detail}{rest} = FOT {fot_part:.2f} sobre todo el lote; "
            + (dz.get("prorrateo") or "Art. 1.1.2.3 y 1.2.2.7 D. Confirmar en el plano qué zona rige por el frente: "
                                      "Art. 2.1.2") + ")")
    if zm:
        out["zona_fot_usado"], out["fot_usado"] = zm["zona"], (split[0] if split else fm(zm))
        if premio_factible(zm, s, front, p) and not (use_calc and calc.get(zm["zona"])):
            r.setdefault("alertas", []).append("premio_ley_8912_aplicado")
    elif normativa.get(r.get("zona_fot_usado") or ""):         # no multifamiliar nearby: FOT only as a reference
        out["zona_fot_usado"] = normativa[r["zona_fot_usado"]][0]["zona"]
    fot = out.get("fot_usado") or r.get("fot_usado")
    forbidden = False
    by_calc = use_calc and bool((calc.get(zm["zona"]) or {}).get("permitido")) if zm else False
    if zm and fot and (not split or by_calc):  # height (Tigre: Ord. 4448/26) and density can leave part of the FOT
        # unused; the parcel calculator already applied them (only the sector's prohibitions are left)
        fot, limits, forbidden = _caps(zm, fot, r, cfg, s, front, lower=not by_calc)
        out["fos_efectivo"] = r.pop("fos_efectivo", None)
        out["fot_efectivo"], out["limite_fot"] = round(fot, 2), "; ".join(limits)
    if fot:
        out["m2_construibles"], out["incidencia_usd_m2"] = round(s * fot), round(price / (s * fot), 1)
    # Fase 6, paso 4 (ranking.py): whether the zone used allows flats by right, for every evaluated listing
    out["multifamiliar_estado"] = ("No" if forbidden else mf(zm)) if zm else None
    why_multi = "no_admite_multifamiliar"
    if zm and forbidden:
        why_multi = "multifamiliar_prohibido_ord_4448"
    elif zm:
        allowed = mf(zm) == "Sí"
        m2, inc = s * fot, price / (s * fot)
        if m2 <= c["m2_construibles_min"]:
            why_multi = "m2_insuficientes"
        elif inc < c["incidencia_max_usd"]:
            (hits if allowed else near).append("multifamiliar" if allowed else "multifamiliar condicional")
        elif inc < c["incidencia_casi_max_usd"] and allowed:
            near.append("multifamiliar")
        else:
            why_multi = "incidencia_alta"
        if split and allowed and why_multi in ("m2_insuficientes", "incidencia_alta") and split[2] > split[0]:
            # prorated it doesn't close, but it would with one zone on the whole lot: a near miss, never lost
            m2b = s * split[2]
            if m2b > c["m2_construibles_min"] and price / m2b < c["incidencia_casi_max_usd"]:
                near.append("multifamiliar solo si una zona rige todo el lote")
                m2w = s * split[1]
                r.setdefault("alertas", []).append(
                    f"una_zona_en_todo_el_lote (con {split[3]} en todo el lote: FOT {split[2]:g}, {m2b:.0f} m2, "
                    f"incidencia {price / m2b:.0f} USD/m2, si es frentista a la avenida de esa zona, Art. 2.1.2; "
                    f"con el uso multifamiliar en todo el lote y el FOT de cada zona, Art. 1.2.2.7 B: FOT "
                    f"{split[1]:.2f}, {m2w:.0f} m2, incidencia {price / m2w:.0f} USD/m2, si la profundidad no pasa "
                    f"la mitad de la manzana)")
                why_multi = ""

        cz0 = calc.get(zm["zona"]) if use_calc else None
        full = (cz0 or {}).get("m2_sin_escalonamiento")
        if full and allowed and why_multi in ("m2_insuficientes", "incidencia_alta") and not split:
            # Tigre, Ord. 4448 art. 12 k a (the intermediate height isn't defined): with the sector's height it closes
            if full > c["m2_construibles_min"] and price / full < c["incidencia_casi_max_usd"]:
                near.append("multifamiliar solo con la altura del sector (art. 12 k a)")
                r.setdefault("alertas", []).append(
                    f"escalonamiento_12k ({cz0['m2']} m2 con el escalonamiento por distancia a la avenida; con la "
                    f"altura del sector {full} m2, incidencia {price / full:.0f} USD/m2)")
                why_multi = ""

    cz = calc.get(out.get("zona_fot_usado") or "")
    if cz:
        out["m2_calculadora"], out["fot_calculadora"] = cz["m2"], cz["fot_efectivo"]
        out["tope_calculadora"] = cz["tope"] if cz["permitido"] else "no cumple"
        out["calculadora"] = calc_summary(cz)

    # vía loteo / agrupadas: lots or houses (flats have their own vía, with its 1.300 m2 minimum), in the nearby
    # zone that yields the most of them
    with_lots = [(x, u) for x, u in evals if any(u[k] is not None for k in LOTS)]
    zl, ul = max(with_lots, key=lambda t: (_lots(t[1]), _lots_approval(t[1]))) if with_lots else (None, None)
    if zl and shares:            # parcel in two zones: each zone's lots or houses only on its part (1.2.2.7 D)
        best_l = _per_zone(with_lots, shares, lambda t: (_lots(t[1]), _lots_approval(t[1])))
        ul = _prorate_units(best_l, shares)
        zl = best_l[max(best_l, key=lambda z: shares[z])][0]
    if zl and density_boost(zl, s, front, p) > 1 and "premio_ley_8912_aplicado" not in r.get("alertas", []):
        r.setdefault("alertas", []).append("premio_ley_8912_aplicado")      # San Fernando: more houses (3.20.4)

    # units of every product (Excel: 'Unidades por derecho' / 'con O.T./UE'): the best of both vías
    for k in ("lotes_frente_propio", "lotes_calle_interna", "agrupadas_calle", "agrupadas_acceso_comun"):
        out[k] = ul[k] if ul else None
    out["multifamiliar_unidades"] = um["multifamiliar_unidades"] if um else None
    out["ue_unidades"] = max((u["ue_unidades"] or 0 for u in (um, ul) if u), default=0) or None
    by_right = max(out["multifamiliar_unidades"] or 0, _lots(ul) if ul else 0)
    approval = max([by_right] + [out[k] or 0 for k in WITH_APPROVAL])
    out["unidades_por_derecho"], out["unidades_con_aprobacion"] = by_right, approval
    out["mejor_producto"] = best_product({**out, "unidades_por_derecho": by_right, "unidades_con_aprobacion": approval})
    out["usd_por_unidad_derecho"] = round(price / by_right) if by_right else None
    out["usd_por_unidad_aprobacion"] = round(price / approval) if approval else None
    zu = zl or zm
    out["zona_unidades"], out["relevancia"] = (zu["zona"], zu["relevancia"]) if zu else (None, None)
    out["requiere_cloaca"] = bool(zm) and (um["requiere_cloaca"] or "requiere_cloaca" in zm["flags"])    # _para_max or _multifamiliar
    if front is None and ul and _lots(ul):
        r.setdefault("alertas", []).append("frente_desconocido")

    lots = _lots(ul) if ul else 0
    out["unidades_loteo"] = lots or None
    out["usd_por_unidad_loteo"] = round(price / lots) if lots else None
    unit_area = None
    if zl:           # land per unit of the product: a house of the agrupadas, or a lot of the subdivision
        by_house = (ul["agrupadas_calle"] or 0) >= (ul["lotes_frente_propio"] or 0)
        unit_area = ((ul.get("m2_por_casa") or _f(zl["m2_terreno_por_unidad"])) if by_house else None) or \
            _f(zl["subdiv_sup_min"])
    # small lot of the same localidad; with too few of them, of the whole partido
    where = r.get("localidad") if medians.get(r.get("localidad") or "") else PARTIDO
    comp = medians.get(where)
    out["mediana_usd_m2_lote"] = comp["mediana_usd_m2"] if comp else None
    out["comparables_n"] = comp["n"] if comp else 0
    out["comparables"] = f"{where} {comp['mediana_usd_m2']} USD/m2 ({comp['n']} lotes)" if comp else "sin comparables"
    value = round(comp["mediana_usd_m2"] * unit_area) if comp and unit_area else None
    out["valor_lote_estimado"] = value
    out["ratio_compra_reventa"] = round(price / lots / value, 2) if value and lots else None

    def cheap(n_units: int) -> bool:
        return bool(value) and price / n_units / value <= p["umbral_ratio_loteo"]

    why_lot = ""
    if zl:
        if lots >= p["unidades_min"] and cheap(lots):
            hits.append("loteo_agrupadas")
        elif _lots_approval(ul) >= p["unidades_min"] and cheap(_lots_approval(ul)):
            near.append("loteo_agrupadas solo con aprobación")
        else:
            why_lot = "pocas_unidades" if _lots_approval(ul) < p["unidades_min"] else "usd_por_unidad_alto"

    if p.get("factibilidad_cloacal_uf") and (out["multifamiliar_unidades"] or 0) > p["factibilidad_cloacal_uf"]:
        extra.append("factibilidad_cloacal_4312")          # Vicente López, C.O.U. 4.3.4.12-13 (Gonzalo, 30/11/2026)
    if out.get("agrupadas_acceso_comun") and p.get("m2_min_agrupadas_acceso_comun"):
        extra.append("agrupadas_art_71")
    if p.get("senales_loteo") and out.get("lotes_calle_interna"):     # Tigre, Gonzalo 24/11/2026 (10.7 #5)
        extra += p["senales_loteo"].get("flags") or ["cesion_ley_8912", "relleno_cota_375"]
        if total > p["senales_loteo"]["cerrado_sup_min"]:
            extra.append("cesion_ley_14449")
    out["gran_predio"] = bool(housing) and total >= p["sup_min_gran_predio"]
    if hits:
        out["resultado"], out["via"] = "oportunidad", " + ".join(hits)
    elif near:
        out["resultado"], out["via"] = "casi", " + ".join(near)
    elif out["gran_predio"]:
        out["resultado"], out["via"] = "gran_predio", "gran_predio"
    elif not housing:
        out["motivo_descarte"] = "zona_sin_vivienda"
    else:
        out["motivo_descarte"] = " + ".join(x for x in (why_multi, why_lot) if x)
    return out
