"""Fase 6, paso 4: one ranking per product, without building costs (PLAN - Fase 6, sections 2 and 3).

Each list is ordered by venta USD/m2 - incidencia USD/m2, both shown:

  multifamiliar  (by right; "condicional" zones such as Rm1 or Cm1 go to a list of their own)
                 venta      = new flat of the localidad (rentabilidad.tabla, the same public reports as before)
                 incidencia = price / m2 construibles (the parcel calculator when it is on)
  casas          agrupadas (a la calle or con acceso común), by right
                 venta      = small-lot USD/m2 of the localidad, until there is a value for new houses
                 incidencia = price / m2 of land (con acceso común, minus the common part, productos.pct_acceso_comun)
  lotes          lots with their own front, or with an internal street (needs approval: flagged)
                 venta      = small-lot USD/m2 of the localidad (Fase 4 comparables)
                 incidencia = price / m2 of sellable land (with an internal street, minus productos.pct_calle)

What enters a list (proposal for the plan's duda 1, to validate): the size minimum only, no incidence threshold.
  multifamiliar: zone that allows it by right (or conditionally: flagged) and more than criterio.m2_construibles_min
  casas / lotes: at least productos.unidades_min units of that product.
A listing that fits two products is in both, each with its own figures (Gonzalo, 28/11/2026). Only listings with
their parcel confirmed in the cadastre enter the lists; the others go to "revisar a mano" with the same figures.
No costs and no margin: rentabilidad.py is not used while ranking.activo is on.
"""

from __future__ import annotations

import math

from .rentabilidad import SaleValues

PRODUCTS = ("multifamiliar", "multifamiliar_condicional", "casas", "lotes")
TITLES = {"multifamiliar": "Multifamiliar", "multifamiliar_condicional": "Multifamiliar condicional",
          "casas": "Casas agrupadas", "lotes": "Lotes"}
COLUMNS = ["ranking"] + [f"rk_{p}_{k}" for p in PRODUCTS for k in ("puesto", "indicador", "venta", "incidencia", "nota")]


def _f(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def figures(r: dict, values: SaleValues, cfg: dict) -> dict[str, dict]:
    """{product: {venta, incidencia, indicador, nota}} for every product the listing is big enough for."""
    c, p = cfg["criterio"], cfg["productos"]
    price, s = _f(r.get("precio_usd")), _f(r.get("superficie_m2"))
    if not price or not s or not r.get("zonas_candidatas"):
        return {}
    out = {}
    m2 = _f(r.get("m2_construibles"))
    state = r.get("multifamiliar_estado")
    if state in ("Sí", "Condicional") and m2 and m2 > c["m2_construibles_min"]:
        sale, source = values.get(*(n or "" for n in (r.get("localidad"), r.get("barrio_usado"), r.get("barrio"))))
        inc = price / m2
        note = [f"venta: {source}", f"{m2:,.0f} m2 construibles en {r.get('zona_fot_usado') or '?'}"]
        if state == "Condicional":      # not by right (O.T. or the zone sheet's conditions): its own list
            note.insert(0, "no es por derecho: O.T. o condiciones de la hoja de zona")
        key = "multifamiliar" if state == "Sí" else "multifamiliar_condicional"
        out[key] = {"venta": sale, "incidencia": inc, "nota": "; ".join(note)}
    lot = _f(r.get("mediana_usd_m2_lote"))
    lot_note = f"venta: lote chico de {r.get('comparables') or 'la zona'}"
    share = 1 - p["pct_calle"]
    share_common = 1 - p.get("pct_acceso_comun", p["pct_calle"])
    n_street, n_common = int(_f(r.get("agrupadas_calle")) or 0), int(_f(r.get("agrupadas_acceso_comun")) or 0)
    if max(n_street, n_common) >= p["unidades_min"]:
        common = n_street < p["unidades_min"]
        land = s * (share_common if common else 1)
        out["casas"] = {"venta": lot, "incidencia": price / land,
                        "nota": f"{max(n_street, n_common)} casas agrupadas "
                                + ("con acceso común (sin la parte común)" if common else "a la calle")
                                + f" en {r.get('zona_unidades') or '?'}; {lot_note} (falta el valor de casa nueva)"}
    n_own, n_inner = int(_f(r.get("lotes_frente_propio")) or 0), int(_f(r.get("lotes_calle_interna")) or 0)
    if max(n_own, n_inner) >= p["unidades_min"]:
        inner = n_own < p["unidades_min"]
        land = s * (share if inner else 1)
        out["lotes"] = {"venta": lot, "incidencia": price / land,
                        "nota": f"{max(n_own, n_inner)} lotes "
                                + ("con calle interna (con aprobación; sin la calle)" if inner else "con frente propio")
                                + f" en {r.get('zona_unidades') or '?'}; {lot_note}"}
    doubt = next((a for a in str(r.get("alertas") or "").split("; ") if a.startswith("zona_dudosa_en_plano")), "")
    for v in out.values():
        v["indicador"] = v["venta"] - v["incidencia"] if v["venta"] else None
        if doubt:
            v["nota"] = "ZONA DUDOSA " + doubt[len("zona_dudosa_en_plano "):] + "; " + v["nota"]
    return out


def confirmed(r: dict) -> bool:
    return r.get("ubicacion_catastral") == "confirmada"


def apply(rows: list[dict], cfg: dict) -> dict[str, list[dict]]:
    """Fill the ranking columns of every row; return the lists {product: rows best first} (confirmed parcels) and
    'revisar' (the rest of the listings that fit a product, best first by their best indicator)."""
    values = SaleValues(cfg)
    lists: dict[str, list[dict]] = {k: [] for k in PRODUCTS}
    check = []
    for r in rows:
        r.update({k: None for k in COLUMNS})
        r["_rk"] = figures(r, values, cfg)
        for prod, v in r["_rk"].items():
            r[f"rk_{prod}_venta"] = round(v["venta"]) if v["venta"] else None
            r[f"rk_{prod}_incidencia"] = round(v["incidencia"])
            r[f"rk_{prod}_indicador"] = round(v["indicador"]) if v["indicador"] is not None else None
            r[f"rk_{prod}_nota"] = v["nota"]
            if confirmed(r):
                lists[prod].append(r)
        if r["_rk"] and not confirmed(r):
            check.append(r)

    def key(prod):
        return lambda r: -(r["_rk"][prod]["indicador"] if r["_rk"][prod]["indicador"] is not None
                           else -r["_rk"][prod]["incidencia"] - 1e6)
    for prod in PRODUCTS:
        lists[prod].sort(key=key(prod))
        for i, r in enumerate(lists[prod], 1):
            r[f"rk_{prod}_puesto"] = i
    best = lambda r: max((v["indicador"] for v in r["_rk"].values() if v["indicador"] is not None), default=-1e9)  # noqa: E731
    check.sort(key=lambda r: -best(r))
    for r in rows:
        r["ranking"] = "; ".join(f"{TITLES[p]} #{r[f'rk_{p}_puesto']}" for p in PRODUCTS if r.get(f"rk_{p}_puesto")) \
            or ("revisar a mano: " + ", ".join(TITLES[p] for p in r["_rk"]) if r["_rk"] else None)
    lists["revisar"] = check
    return lists


def in_ranking(r: dict) -> bool:
    return bool(r.get("ranking"))
