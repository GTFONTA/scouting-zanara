"""Fase 6, paso 3: calculadora por parcela. m2 construibles de vivienda multifamiliar sobre el polígono real del lote.

Rules per zone in data/calculadora_<padron>.yaml (San Isidro: C.O.U. T.O. 2022, each alternative with its article).
For each alternative the lot meets (front, surface, street it fronts, localidad):

  huella      the part of the parcel inside the buildable band: from the retiro de frente to the profundidad edificable
              of each street it fronts (pulmón E = k x side of the block, or fondo libre F = 0,5 (L - 20)), minus the
              side setbacks of towers; capped by FOS x surface
  envolvente  huella x niveles (levels the zone's height allows)
  m2          min(FOT x surface, envolvente); tope = which of the two rules

and the alternative with the most m2 is kept. Every street front counts, so a corner lot builds along both.
The block (manzana) is the union of the padrón parcels with the same nomenclatura up to the manzana; its side
along the lot's depth is A. For the blocks of the code's Anexo VI the pulmón is the one drawn on the block's sheet
(Boletín extra 1034, georeferenced on the ARBA parcels by tools/fase6_anexo6.py into
data/pulmones_anexo6_<padron>.geojson): the buildable band of each front ends where the drawn pulmón starts inside the
lot ("afectará todo el ancho del predio"); a lot the pulmón doesn't touch, or a front the pulmón reaches open, keeps the
fondo libre F = 0,5 (L - 20) (the sheet's own note). Sheets that say "no corresponde fijar pulmón" use the fondo libre
(or the 3 m they fix). Blocks listed in data/pulmones_anexo6_<padron>.yaml with no readable sheet (Decreto 2611/94)
keep the formula as an estimate and the result says so.

Radios come from the zoning map (data/radios_<padron>.geojson, tools/fase6_radios.py); conditions 'radio'/'no_radio'.
Levels: the count the zone sheet fixes, or the height over altura_piso_m (2,80 m, Gonzalo 29/11/2026) minus the
planta baja libre.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

import yaml
from shapely.geometry import Polygon
from shapely.ops import nearest_points, unary_union

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=4)
def rules(slug: str) -> dict:
    p = ROOT / "data" / f"calculadora_{slug}.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}


ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}


def _block_key(cca: str) -> tuple[str, str, str]:
    """(circunscripción, sección, manzana or 'F' + fracción) of an ARBA nomenclatura (cca)."""
    manzana, fraccion = cca[28:35], cca[21:28]
    return cca[3:5], cca[5:7], manzana if manzana != "0000000" else "F" + fraccion


def _anexo_key(circ_secc: str, value) -> tuple[str, str, str]:
    """'VIII-D', '88a' -> ('08', '0D', '008800A'); 'fraccion 1' -> (.., 'F0001000')."""
    circ, secc = circ_secc.split("-")
    c, s, v = f"{ROMAN[circ]:02d}", f"0{secc}", str(value).strip().lower()
    m = re.match(r"fraccion\s+(\d+)", v)
    if m:
        return c, s, f"F{int(m.group(1)):04d}000"
    m = re.match(r"(\d+)([a-z]?)$", v)
    return c, s, f"{int(m.group(1)):04d}00{m.group(2).upper() or '0'}"


@lru_cache(maxsize=4)
def parcelamiento_rules(slug: str) -> dict:
    """Zone -> its exceptions to the minimum lot (data/parcelamiento_<slug>.yaml), manzanas as block keys."""
    p = ROOT / "data" / f"parcelamiento_{slug}.yaml"
    if not p.exists():
        return {}
    out = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    for rules in out.values():
        for ex in rules:
            ex["radios"] = [str(x).lower() for x in ex.get("radios") or []]
            ex["_keys"] = {_anexo_key(cs, v) for cs, vals in (ex.get("manzanas") or {}).items() for v in vals}
    return out


@lru_cache(maxsize=4)
def anexo_pulmones(slug: str) -> dict:
    """Block key -> 'Índice N - ...' (pulmón drawn in the Anexo VI) or 'sin pulmón'."""
    p = ROOT / "data" / f"pulmones_anexo6_{slug}.yaml"
    if not p.exists():
        return {}
    d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out = {}
    for name, by_cs in (d.get("con_dibujo") or {}).items():
        for cs, values in by_cs.items():
            for v in values:
                out.setdefault(_anexo_key(cs, v), name)
    for cs, values in (d.get("sin_pulmon") or {}).items():
        for v in values:
            out[_anexo_key(cs, v)] = "sin pulmón"
    return out


@lru_cache(maxsize=4)
def radio_layer(slug: str) -> list:
    """[(zone label of the map, radio, geometry EPSG:5347)] from data/radios_<slug>.geojson (tools/fase6_radios.py)."""
    p = ROOT / "data" / f"radios_{slug}.geojson"
    if not p.exists():
        return []
    import json

    import pyproj
    from shapely.geometry import shape
    from shapely.ops import transform
    tr = pyproj.Transformer.from_crs(4326, 5347, always_xy=True).transform
    fc = json.loads(p.read_text(encoding="utf-8"))
    return [(f["properties"]["zona"], f["properties"].get("radio") or "", transform(tr, shape(f["geometry"])))
            for f in fc["features"]]


@lru_cache(maxsize=4)
def anexo_layer(slug: str) -> dict:
    """Block key -> its Anexo VI sheet (tools/fase6_anexo6.py): estado ('dibujo', 'sin_pulmon', 'fondo_libre_3',
    'formula', 'no_leido'), 'g' (the drawn pulmón, EPSG:5347, or None), clave, pagina_pdf, notas."""
    p = ROOT / "data" / f"pulmones_anexo6_{slug}.geojson"
    if not p.exists():
        return {}
    import json

    import pyproj
    from shapely.geometry import shape
    from shapely.ops import transform
    tr = pyproj.Transformer.from_crs(4326, 5347, always_xy=True).transform
    out = {}
    for f in json.loads(p.read_text(encoding="utf-8"))["features"]:
        pr = f["properties"]
        sheet = {**pr, "g": transform(tr, shape(f["geometry"])).buffer(0) if f["geometry"] else None}
        for k in pr.get("claves_padron") or []:
            out[tuple(k.split("-"))] = sheet
    return out


def parcel_label(cca: str) -> str:
    """'000400B' (cca[35:42]) -> '4b', the number printed on the sheets."""
    num, letter = cca[35:39], cca[41]
    return f"{int(num)}{'' if letter == '0' else letter.lower()}" if num.isdigit() else ""


def map_label(zone: str) -> str:
    """Zone name of normativa_zonas.csv -> label printed on the map: Ca1-AC -> Ca1C, APP/2 -> APP2, CR1-A -> CR1."""
    z = zone.replace("/", "")
    z = re.sub(r"-AC$", "C", z)
    return re.sub(r"-[AB]$", "", z)


def _coords(g) -> list[tuple[float, float]]:
    geoms = getattr(g, "geoms", [g])
    return [c for x in geoms for c in x.exterior.coords]


def _direction(g, axis) -> tuple[tuple[float, float], tuple[float, float]]:
    """(point of the street axis closest to the lot, unit vector from it into the lot): the lot's depth direction."""
    a, b = nearest_points(axis, g.centroid)
    dx, dy = b.x - a.x, b.y - a.y
    n = math.hypot(dx, dy) or 1.0
    return (a.x, a.y), (dx / n, dy / n)


def _span(g, origin, u) -> tuple[float, float]:
    ds = [(x - origin[0]) * u[0] + (y - origin[1]) * u[1] for x, y in _coords(g)]
    return min(ds), max(ds)


class Calculadora:
    """Needs the padrón (padron.Padron) for the parcel geometry, the streets each parcel fronts and the blocks."""

    def __init__(self, padron, slug: str):
        self.padron, self.r = padron, rules(slug)
        self.g = self.r.get("general", {})
        self._blocks = None
        self.radios = radio_layer(slug)
        self.anexo = anexo_pulmones(slug)
        self.sheets = anexo_layer(slug)
        self.parc = parcelamiento_rules(slug)

    def radio(self, g, zone: str) -> str:
        """Radio of `zone` the lot lies in, read from the zoning map: the radio polygon of that zone that covers most
        of the lot, or the nearest one within 30 m. '' when the map has none there."""
        label = map_label(zone)
        best, best_key = "", None
        for z, radio, geom in self.radios:
            if z != label:
                continue
            d = geom.distance(g)
            if d > 30:
                continue
            key = (-geom.intersection(g).area, d)
            if best_key is None or key < best_key:
                best, best_key = radio, key
        return best

    def map_shows(self, g) -> str:
        """Zone and radio the map shows under the lot (most of its area), e.g. 'Rm1 radio 12b'."""
        hits = [(geom.intersection(g).area, z, radio) for z, radio, geom in self.radios if geom.intersects(g)]
        if not hits:
            return ""
        _, z, radio = max(hits)
        return z + (f" radio {radio}" if radio else "")

    def parcelamiento(self, idx: list[int], zone: str) -> dict | None:
        """The minimum lot the zone sheet fixes for this lot's radio or manzana, when it isn't the general one:
        {'sup', 'ancho' (None: the general), 'ot', 'nota', 'avisos' (sectors that can't be placed)}. None: the general."""
        rules = self.parc.get(zone)
        if not rules or not idx:
            return None
        parcels = [self.padron.parcels[i] for i in idx]
        g = unary_union([p["g"] for p in parcels])
        radio = self.radio(g, zone)
        keys = {_block_key(p["cca"]) for p in parcels}
        found, warn = None, []
        for ex in rules:
            if ex["_keys"]:
                hit = bool(keys & ex["_keys"])
            elif ex["radios"]:
                hit = radio in ex["radios"] if radio else False
            else:
                hit = True
            if hit and ex.get("calles"):
                hit = any(re.search(ex["calles"], n.lower()) for p in parcels for n in p["frentes"])
            if not hit:
                continue
            what = (f"{ex['ancho']:g} m y {ex['sup']:g} m2" if ex.get("ancho") else f"{ex['sup']:g} m2") if ex.get("sup") else ""
            if ex.get("parcial"):
                warn.append(f"parcela mínima distinta en {zone}" + (f" radio {radio}" if radio else "") + f": {ex['parcial']}"
                            + (f" ({what})" if what else "") + f"; verificar si el lote está ahí ({ex['art']})")
                continue
            if found is None:
                where = "manzana del Anexo de la hoja" if ex["_keys"] else f"radio {radio}"
                found = {"sup": ex.get("sup"), "ancho": ex.get("ancho"), "ot": bool(ex.get("ot")),
                         "nota": (f"subdivisión a criterio de la O.T. en el {where}" if ex.get("ot") else
                                  f"parcela mínima {what} en el {where}") + f" ({ex['art']})"}
        if not found and not warn:
            return None
        return {**(found or {}), "avisos": warn}

    def levels(self, alt: dict) -> int:
        """Floors with dwellings: fixed by the zone sheet ('niveles_hoja'), or the height over altura_piso_m
        rounded down, minus the planta baja libre where the zone asks for it."""
        if alt.get("niveles_hoja"):
            return int(alt["niveles_hoja"])
        if alt.get("altura"):
            n = math.floor(alt["altura"] / self.g.get("altura_piso_m", 2.8) + 1e-9)
            return max(n - (1 if alt.get("pb_libre") else 0), 1)
        return int(alt["niveles"])

    def available(self, zone: str) -> bool:
        return zone in (self.r.get("zonas") or {})

    def block(self, idx: list[int]):
        """Union of the parcels of the same manzana (nomenclatura up to the manzana: cca[:35])."""
        if self._blocks is None:
            self._blocks = {}
            for i, p in enumerate(self.padron.parcels):
                self._blocks.setdefault(p["cca"][:35], []).append(i)
        keys = {self.padron.parcels[i]["cca"][:35] for i in idx}
        members = [j for k in keys for j in self._blocks.get(k, [])]
        if len(members) < 3:            # a fraction or a lone parcel: no block to measure
            return None
        return unary_union([self.padron.parcels[j]["g"].buffer(0.5) for j in members]).buffer(-0.5)

    # ---------------------------------------------------------------- conditions
    @staticmethod
    def _meets(cond: dict, front: float, s: float, streets: list[str], localidad: str,
               radio: str = "") -> tuple[bool, str]:
        st = " / ".join(streets).lower()
        # radio '' (the map shows none here): the condition passes and the result says to check it
        if cond.get("radio") and radio and radio not in [str(x).lower() for x in cond["radio"]]:
            return False, f"radio {radio} (pide {', '.join(str(x) for x in cond['radio'])})"
        if cond.get("no_radio") and radio in [str(x).lower() for x in cond["no_radio"]]:
            return False, f"radio {radio}"
        if cond.get("calle") and not re.search(cond["calle"], st):
            return False, f"no es frentista a {cond['calle']}"
        if cond.get("no_calle") and re.search(cond["no_calle"], st):
            return False, f"es frentista a {cond['no_calle']}"
        loc = (localidad or "").lower()
        if cond.get("localidad") and not re.search(cond["localidad"], loc):
            return False, "otra localidad"
        if cond.get("no_localidad") and re.search(cond["no_localidad"], loc):
            return False, f"localidad {localidad}"
        if cond.get("ancho_mayor_a") and not front > cond["ancho_mayor_a"]:
            return False, f"frente {front:.1f} m (pide más de {cond['ancho_mayor_a']:g} m; se puede llegar unificando)"
        if cond.get("ancho_min") and front < cond["ancho_min"]:
            return False, f"frente {front:.1f} m (pide {cond['ancho_min']:g} m)"
        if cond.get("sup_min") and s < cond["sup_min"]:
            return False, f"superficie {s:.0f} m2 (pide {cond['sup_min']:g} m2)"
        return True, ""

    # ---------------------------------------------------------------- geometry
    def _huella(self, g, fronts: dict, alt: dict, s: float, block, pulmon: str = "",
                sheet: dict | None = None) -> tuple[float, list[str]]:
        """Buildable footprint area (before FOS) and the notes on how it was drawn. `pulmon`: the Anexo VI entry of
        the block ('Índice N - ...', 'sin pulmón' or ''); `sheet`: its sheet in the Boletín 1034 (anexo_layer)."""
        rf, lat, rule = alt.get("retiro_frente", 0), alt.get("laterales", 0), alt.get("fondo", "F")
        fmin = alt.get("fondo_min", 3)
        bands, near_lm, notes = [], [], []
        drawn, keep, touched, reduced, fronts_zone = None, [], False, False, []
        if rule.startswith("E") and sheet:
            ref = f"Anexo VI, lámina {sheet['clave']} (pág. {sheet['pagina_pdf']} del Boletín extra 1034)"
            st = sheet.get("estado")
            if st == "sin_pulmon":
                rule = "F"
                notes.append(f"sin pulmón según el {ref}: fondo libre")
            elif st == "fondo_libre_3":
                rule = "F3"
                notes.append(f"sin pulmón según el {ref}: fondo libre de 3 m")
            elif st == "dibujo" and sheet.get("g") is not None:
                drawn = sheet["g"]
                notes.append(f"pulmón dibujado en el {ref}")
            elif st == "formula":
                notes.append(f"{ref}: E según fórmula (la lámina no dibuja el pulmón)")
            else:
                notes.append(f"{ref}: no se pudo leer el dibujo, E estimada con la fórmula; verificar")
        elif rule.startswith("E") and pulmon == "sin pulmón":
            rule = "F"
            notes.append("manzana sin trazado de pulmón (Anexo VI, Decreto 2611/94): fondo libre")
        elif rule.startswith("E") and pulmon:
            notes.append(f"pulmón del Anexo VI ({pulmon}) sin lámina en el Boletín 1034 (Decreto 2611/94): "
                         "E estimada con la fórmula, verificar con el dibujo")
        for name in fronts:
            axis = self.padron.name_geom.get(name)
            if axis is None:
                continue
            axis = axis.intersection(g.buffer(80))
            if axis.is_empty:
                continue
            d_lm = g.distance(axis)
            origin, u = _direction(g, axis)
            lo, hi = _span(g, origin, u)
            depth = hi - max(lo, d_lm)
            if drawn is not None:
                # the drawn pulmón is taken off the lot as drawn (it already runs across each parcel's width);
                # the band only stops at the minimum fondo
                f = max(fmin, 0.5 * (depth - 20))
                inside = drawn.intersection(g)
                strip = g.intersection(axis.buffer(d_lm + 3))
                if inside.area < 1:
                    e = depth - f
                    notes.append(f"{name}: el pulmón no toca el lote, fondo libre {f:.1f} m de {depth:.1f} m")
                elif strip.area and drawn.intersection(strip).area > 0.3 * strip.area:
                    e = depth - f           # the pulmón reaches this front open: no E measured from it
                    keep.append(axis.buffer(d_lm + e))
                    notes.append(f"{name}: el pulmón llega abierto a este frente, fondo libre {f:.1f} m de {depth:.1f} m")
                else:
                    e = depth - fmin        # inc. 1: never less than the minimum fondo
                    touched = True
                    red = self.g.get("pulmon_reduccion_fondo_m", 15)
                    if s < self.g.get("pulmon_reduccion_sup_max", 0) and depth > red:
                        keep.append(axis.buffer(d_lm + depth - red))   # inc. 5 a: fondo free of building at most 15 m
                        reduced = True
            elif rule.startswith("E"):
                k = float(rule[1:])
                a = None
                if block is not None:
                    blo, bhi = _span(block, origin, u)
                    a = bhi - blo
                if a is None or a < depth:         # no block, or it can't be measured: the lot's own depth x 2
                    a = 2 * depth
                    notes.append(f"{name}: manzana sin medir (A = 2 x fondo)")
                e = k * a
                if s < self.g.get("pulmon_reduccion_sup_max", 0) and depth - e > self.g.get("pulmon_reduccion_fondo_m", 15):
                    e = depth - self.g["pulmon_reduccion_fondo_m"]
                    notes.append(f"{name}: fondo reducido a 15 m (Art. 1.2.1.2 B inc. 5 a)")
                e = min(e, depth - fmin)
                notes.append(f"{name}: A {a:.0f} m, E {e:.1f} m de {depth:.1f} m de fondo")
            elif rule.startswith("F") and len(rule) > 1:
                e = depth - float(rule[1:])
                notes.append(f"{name}: fondo libre {rule[1:]} m de {depth:.1f} m")
            else:
                f = max(fmin, 0.5 * (depth - 20))
                e = depth - f
                notes.append(f"{name}: fondo libre {f:.1f} m de {depth:.1f} m (F = 0,5 (L - 20))")
            if e <= rf:
                continue
            bands.append(axis.buffer(d_lm + e).difference(axis.buffer(d_lm + rf)))
            near_lm.append(axis.buffer(d_lm + 1.5))
            fronts_zone.append(axis.buffer(d_lm + rf + 2))
        if not bands:
            return 0.0, notes
        area = g.intersection(unary_union(bands))
        if touched:
            pul = drawn.difference(unary_union(keep)) if keep else drawn
            before = area.area
            area = area.difference(pul)
            # what is left behind the pulmón (cut off from every front) is not buildable: E ends at the pulmón
            front = unary_union(fronts_zone)
            area = unary_union([p for p in getattr(area, "geoms", [area]) if p.intersects(front)])
            notes.append(f"pulmón dibujado dentro del lote: se descuentan {before - area.area:.0f} m2 de la franja edificable"
                         + ("; fondo libre limitado a 15 m (Art. 1.2.1.2 B inc. 5 a)" if reduced else ""))
            q = sheet.get("etiquetas_en_su_parcela")
            if q is not None and q < 0.8:
                notes.append(f"ubicación del dibujo aproximada (solo {q:.0%} de los números de parcela de la lámina "
                             "caen en su parcela de ARBA: el loteo cambió desde la lámina)")
        if lat:
            side = g.exterior.difference(unary_union(near_lm)) if isinstance(g, Polygon) else \
                unary_union([p.exterior for p in g.geoms]).difference(unary_union(near_lm))
            area = area.difference(side.buffer(lat))
            notes.append(f"retiros laterales {lat:g} m")
        return area.area, notes

    # ---------------------------------------------------------------- main
    @staticmethod
    def _unified(alt: dict, lots: int) -> dict | None:
        """The tower alternative with the Ra premium for unifying `lots` lots (Art. 1.2.1.3): the first lot is the base
        and each one added gives +10% of the FOT (Gonzalo, 29/11/2026: 2 lots +10%, 3 lots +20%), at most +20% in the
        Área Central, and the higher tower with wider side setbacks of the zone sheet."""
        u = alt.get("unificacion")
        if not u or lots < 2:
            return None
        plus = min(u["fot_por_lote"] * (lots - 1), u["fot_max"])
        return {**alt, "nombre": f"{alt['nombre']} con unificación de {lots} lotes", "fot": round(alt["fot"] * (1 + plus), 3),
                "altura": u["altura"], "laterales": u["laterales"], "unificacion": None,
                "flags": list(alt.get("flags") or []) + [
                    f"premio por unificación +{plus:.0%} de FOT y densidad (10% por cada lote que se suma al "
                    "primero; verificar con la O.T.)"],
                "art": f"{alt.get('art', '')}; {u['art']}"}

    def calc(self, idx: list[int], zone: str, s: float, localidad: str = "", lots: int = 1) -> dict | None:
        """m2 of multifamiliar for the parcel(s) `idx` in `zone` (a row name of normativa_zonas.csv). None when the
        zone has no rules. 'permitido' False: no alternative fits the lot (reasons in 'descartadas'). `lots`: lots
        being unified (englobamiento), for the premiums that ask for it (Ra, Art. 1.2.1.3)."""
        alts = (self.r.get("zonas") or {}).get(zone)
        if not alts or not idx:
            return None
        alts = alts + [u for u in (self._unified(a, lots) for a in alts) if u]
        parcels = [self.padron.parcels[i] for i in idx]
        g = unary_union([p["g"] for p in parcels])
        fronts: dict[str, float] = {}
        for p in parcels:
            for n, v in p["frentes"].items():
                fronts[n] = fronts.get(n, 0) + v
        front = sum(fronts.values())
        streets = sorted(fronts, key=lambda n: -fronts[n])
        block = self.block(idx)
        radio = self.radio(g, zone)
        pulmones = {self.anexo.get(_block_key(p["cca"]), "") for p in parcels} - {""}
        pulmon = sorted(pulmones)[0] if pulmones else ""
        sheet = next((self.sheets[k] for k in (_block_key(p["cca"]) for p in parcels) if k in self.sheets), None)
        best, dropped = None, []
        for alt in alts:
            cond = alt.get("condiciones") or {}
            # width: the front on the street the alternative is about (Av. Ader), else the longest one
            on = [fronts[n] for n in streets if cond.get("calle") and re.search(cond["calle"], n.lower())]
            width = max(on) if on else (fronts[streets[0]] if streets else 0.0)
            ok, why = self._meets(cond, width, s, streets, localidad, radio)
            if not ok:
                dropped.append(f"{alt['nombre']}: {why}")
                continue
            raw, notes = self._huella(g, fronts, alt, s, block, pulmon, sheet)
            huella = min(raw, alt["fos"] * s)
            levels = self.levels(alt)
            env, by_fot = huella * levels, alt["fot"] * s
            m2 = min(env, by_fot)
            flags = list(alt.get("flags") or [])
            if sheet and alt.get("fondo", "F").startswith("E") and "arcela" in (sheet.get("notas") or ""):
                for lab in filter(None, (parcel_label(p["cca"]) for p in parcels)):
                    if re.search(rf"(?<![\w.,]){re.escape(lab)}(?![\w.,])", sheet["notas"], re.I):
                        flags.append(f"la lámina del Anexo VI trae una regla particular para la parcela {lab}: "
                                     f"\"{sheet['notas'][:300]}\"")
                        break
            if (cond.get("radio") or cond.get("no_radio")) and not radio:
                shown = self.map_shows(g)
                flags.append(f"el plano muestra {shown} en este lote: verificar la zona y el radio" if shown
                             else "el plano no muestra el radio en este lote: verificarlo")
            res = {"alternativa": alt["nombre"], "m2": round(m2), "fot_efectivo": round(m2 / s, 2) if s else None,
                   "tope": "FOT" if by_fot <= env else ("FOS" if raw > alt["fos"] * s else "envolvente"),
                   "huella_m2": round(huella), "niveles": levels, "fot_zona": alt["fot"],
                   "notas": notes, "flags": flags, "art": alt.get("art", ""),
                   "habilita": bool(alt.get("habilita"))}
            if best is None or res["m2"] > best["m2"]:
                if best is not None:
                    dropped.append(f"{best['alternativa']}: da menos ({best['m2']} m2)")
                best = res
            else:
                dropped.append(f"{alt['nombre']}: da menos ({res['m2']} m2)")
        out = best or {"alternativa": None, "m2": 0, "fot_efectivo": 0, "tope": "", "notas": [], "flags": [], "art": ""}
        out.update({"zona": zone, "permitido": best is not None, "descartadas": dropped, "frente_m": round(front, 1),
                    "calles": streets, "radio": radio, "pulmon_anexo": pulmon,
                    "lamina_anexo": f"{sheet['clave']} ({sheet['estado']})" if sheet else ""})
        if best is not None:
            out["flags"] += self._extras(g, fronts, best, s, localidad)
        return out

    def _extras(self, g, fronts: dict, best: dict, s: float, localidad: str) -> list[str]:
        """Parking and street widening, reported (not in the m2)."""
        out = []
        per_unit = (self.g.get("cocheras_por_unidad_localidad") or {}).get(localidad, self.g.get("cocheras_por_unidad", 1.5))
        units = best["m2"] / 70 if best["m2"] else 0          # ~70 m2 per flat, just to size the parking
        need = units * per_unit * self.g.get("modulo_cochera_m2", 25) + self.g.get("rampa_m2", 40)
        per_level = 0.8 * s                                   # 50% of the free 40% stays absorbent (Art. 1.1.2.3)
        levels = math.ceil(need / per_level) if per_level else 0
        if levels >= self.g.get("subsuelos_alerta", 2):
            out.append(f"cocheras: {per_unit:g} por unidad pide unos {levels} subsuelos (Art. 1.2.2.1 inc. 9)")
        for name, length in fronts.items():
            for pat, half in (self.g.get("ensanches") or {}).items():
                if re.search(pat, name.lower()):
                    axis = self.padron.name_geom.get(name)
                    d = g.distance(axis) if axis is not None else None
                    if d is not None and half - d > 0.5:
                        ced = (half - d) * length
                        out.append(f"calle a ensanchar ({name}, nueva L.M. a {half:g} m del eje): cesión de ~{ced:.0f} m2; "
                                   f"cedida voluntariamente suma FOT sobre ella, +{ced * best['fot_zona']:.0f} m2 "
                                   f"(Art. 1.2.4.1 inc. 8; verificar el tramo)")
                    break
        return out


def summary(res: dict) -> str:
    """One line for the mail and the sheet."""
    if not res:
        return ""
    shown = res.get("radio") and f"radio {res['radio']}" not in (res.get("alternativa") or "")
    zona = res["zona"] + (f" radio {res['radio']}" if shown else "")
    if not res["permitido"]:
        return f"{zona}: multifamiliar no cumple ({'; '.join(res['descartadas'])})"
    return (f"{zona} {res['alternativa']}: {res['m2']} m2 (FOT efectivo {res['fot_efectivo']:g} de "
            f"{res['fot_zona']:g}, tope {res['tope']}; huella {res['huella_m2']} m2 x {res['niveles']} niveles). "
            + "; ".join(res["notas"] + res["flags"]) + (f". {res['art']}" if res["art"] else ""))
