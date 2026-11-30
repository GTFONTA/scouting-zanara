"""Fase 6, Tigre: calculadora por parcela (Gonzalo, 30/11/2026). Same interface as calculadora.Calculadora.

Rules in municipios/tigre/calculadora.yaml; FOT, FOS, density and setbacks of each zone from normativa_zonas.csv.

  height    Ord. 4448/26: the sector of the parcel (alturas.py), then art. 12 k:
              b) width of the street: the widest street the parcel fronts, by its OSM class: under 12 m PB+6,
                 12-20 m PB+8, avenue no cap;
              a) where the zone has several heights in the localidad (a gradient): up to 50 m from an avenue the
                 sector's height, 50-100 m an intermediate one, beyond 100 m the lowest of the zone there.
            Zones not in the ordinance: altura_max of the sheet, if it has one. Levels = PB + N.
  footprint the parcel polygon minus the setbacks of the sheet: front, rear (L - base) / 2 within 3 and 15 / 20 m
            (art. 46), the lateral of the sheet on one side for lots over 11 m (art. 45 f); towers (Tc, Tr) H/10 and
            at least 4 m on both sides over a 7 m base.
  art. 54   premium over FOT, FOS and density, at most 70%: a) width of the lot (corner: the shorter side),
            b) separation from each lateral boundary (>= 4 m, 3% per m, 15% per side), c) voluntary front setback
            (3% per m, up to 15%), d) smaller footprint than the FOS (up to 10%); e) not used (Gonzalo).
            Every combination of b, c and d is tried and the one with the most m2 is kept:
              m2 = min(FOT x (1 + P) x s, planta x niveles, density x (1 + P) x m2/hab x s)
            with planta >= 190 m2 (only the last floor may be smaller).
"""

from __future__ import annotations

import csv
import json
import math
import re
from functools import lru_cache
from itertools import product

import pyproj
import yaml
from shapely.geometry import LineString, Polygon, shape
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree

from . import alturas
from .calculadora import _direction, _span
from .config import path
from .locate import _plain

_TO_M = pyproj.Transformer.from_crs(4326, 5347, always_xy=True).transform
_TO_LL = pyproj.Transformer.from_crs(5347, 4326, always_xy=True).transform


def _f(v) -> float | None:
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _meters(v) -> float | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)", str(v or ""))
    return float(m.group(1).replace(",", ".")) if m else None


@lru_cache(maxsize=2)
def _rules(file: str) -> dict:
    return yaml.safe_load(path(file).read_text(encoding="utf-8")) or {}


class CalculadoraTigre:
    def __init__(self, padron, cfg: dict):
        self.padron, self.cfg = padron, cfg
        self.r = _rules((cfg.get("parcela") or {}).get("calculadora_reglas") or "municipios/tigre/calculadora.yaml")
        self.g = self.r.get("general", {})
        self.zones: dict[str, dict] = {}
        with open(path(cfg["productos"]["normativa_csv"]), encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if _f(row["fot"]) and row["zona"] not in self.zones:
                    self.zones[row["zona"]] = row
        self.heights = alturas.for_config(cfg)
        self.gradient: dict[tuple[str, str], list[int]] = {}
        for s in (self.heights.sectors if self.heights else []):
            self.gradient.setdefault((s["zona"].lower(), _plain(s["localidad"])), []).append(int(s["pb"]))
        self.gradient = {k: sorted(set(v)) for k, v in self.gradient.items()}
        self.k12 = cfg["productos"].get("art_12k") or {}
        self.kinds: dict[str, set] = {}
        avenues = []
        ave_name = re.compile((self.r.get("art_12k") or {}).get("avenida_nombre") or "^avenida", re.I)
        fc = json.loads(path(cfg["zonificacion"]["calles_geojson"]).read_text(encoding="utf-8"))
        for f in fc["features"]:
            pr, name = f["properties"], (f["properties"].get("nombre") or "").strip()
            kind = pr.get("tipo") or ""
            if name:
                self.kinds.setdefault(name, set()).add(kind)
            if f.get("geometry") and (kind in (self.k12.get("clases_avenida") or []) or ave_name.search(name)):
                avenues.append(transform(_TO_M, shape(f["geometry"])))
        self.avenues = avenues
        self.ave_tree = STRtree(avenues) if avenues else None

    # ------------------------------------------------------------ interface shared with calculadora.Calculadora
    def available(self, zone: str) -> bool:
        return zone in self.zones

    def parcelamiento(self, idx, zone):
        return None

    def radio(self, g, zone: str) -> str:
        return ""

    def map_shows(self, g) -> str:
        return ""

    # ------------------------------------------------------------ geometry helpers
    def _axis(self, name: str, g):
        axis = self.padron.name_geom.get(name)
        if axis is None:
            return None
        axis = axis.intersection(g.buffer(80))
        return None if axis.is_empty else axis

    @staticmethod
    def _dir(axis, g) -> tuple[float, float] | None:
        """Unit direction of the street piece closest to the lot."""
        near = axis.intersection(g.buffer(30))
        lines = [x for x in getattr(near, "geoms", [near]) if isinstance(x, LineString) and x.length > 1]
        if not lines:
            return None
        ln = max(lines, key=lambda x: x.length)
        (x0, y0), (x1, y1) = ln.coords[0], ln.coords[-1]
        n = math.hypot(x1 - x0, y1 - y0) or 1.0
        return (x1 - x0) / n, (y1 - y0) / n

    def corner(self, g, fronts: dict) -> tuple[bool, float]:
        """(is a corner, width for art. 54 a): two fronting streets crossing at more than angulo_min; the width of a
        corner is its shorter side, else the front on the main street."""
        streets = sorted((n for n in fronts if fronts[n] >= 3), key=lambda n: -fronts[n])
        if not streets:
            return False, 0.0
        lim = math.cos(math.radians((self.r.get("esquina") or {}).get("angulo_min", 45)))
        dirs = {}
        for n in streets[:3]:
            axis = self._axis(n, g)
            d = self._dir(axis, g) if axis is not None else None
            if d:
                dirs[n] = d
        main = streets[0]
        for n in streets[1:3]:
            if main in dirs and n in dirs and abs(dirs[main][0] * dirs[n][0] + dirs[main][1] * dirs[n][1]) < lim:
                return True, min(fronts[main], fronts[n])
        return False, fronts[main]

    def is_corner(self, idx: list[int]) -> bool:
        parcels = [self.padron.parcels[i] for i in idx]
        g = unary_union([p["g"] for p in parcels])
        fronts: dict[str, float] = {}
        for p in parcels:
            for n, v in p["frentes"].items():
                fronts[n] = fronts.get(n, 0) + v
        return self.corner(g, fronts)[0]

    # ------------------------------------------------------------ height
    def height(self, g, zone: str, row: dict, localidad: str, fronts: dict) -> dict:
        """{'niveles', 'niveles_sin_escalonamiento', 'notas', 'flags'}; niveles None: no height limit."""
        c = g.centroid
        lon, lat = _TO_LL(c.x, c.y)
        cap = self.heights.cap(zone, localidad, lat, lon) if self.heights else None
        notes, flags = [], []
        if not cap:
            piso = self.g.get("altura_piso_m", 2.8)
            for pat, sheet in (self.r.get("alturas_planilla") or {}).items():
                if re.search(pat, zone):
                    if sheet.get("pb") is not None:
                        n = int(sheet["pb"]) + 1
                        what = f"PB+{sheet['pb']}"
                    else:
                        n = int(math.floor(sheet["altura_m"] / piso + 1e-9)) - (1 if sheet.get("pb_libre") else 0)
                        what = f"{sheet['altura_m']:g} m" + (" con planta baja libre" if sheet.get("pb_libre") else "")
                    n = max(n, 1)
                    return {"niveles": n, "niveles_sin_escalonamiento": n,
                            "flags": [f"altura {what}: {sheet['fuente']}"] if sheet.get("pb_libre") else [],
                            "notas": [f"{what} ({sheet['fuente']}): {n} niveles de vivienda"]}
            h = _meters(row.get("altura_max"))
            if not h:
                return {"niveles": None, "niveles_sin_escalonamiento": None, "notas": ["sin altura máxima en la norma"],
                        "flags": []}
            n = max(int(math.floor(h / self.g.get("altura_piso_m", 2.8) + 1e-9)), 1)
            return {"niveles": n, "niveles_sin_escalonamiento": n, "flags": [],
                    "notas": [f"altura {h:g} m de la planilla: {n} niveles de {self.g.get('altura_piso_m', 2.8):g} m"]}
        pb0 = pb = int(cap["pb"])
        notes.append(f"Ord. 4448 PB+{pb0} ({cap['fuente']})")
        if cap.get("aviso"):
            flags.append(cap["aviso"])
        # 12 k b) width of the street: the widest one the parcel fronts (an unknown class never caps)
        kinds = set().union(*(self.kinds.get(n, set()) for n in fronts)) if fronts else set()
        if kinds and not kinds & set(self.k12.get("clases_avenida") or []) and \
                not any(re.search((self.r.get("art_12k") or {}).get("avenida_nombre") or "^avenida", n, re.I) for n in fronts):
            if kinds & set(self.k12.get("clases_media") or []):
                lim, what = self.k12.get("pb_calle_media", 8), "calle de 12 a 20 m"
            else:
                lim, what = self.k12.get("pb_calle_angosta", 6), "calle de menos de 12 m"
            if lim < pb:
                pb = lim
                notes.append(f"12 k b: {what} ({', '.join(sorted(kinds - {''}))} en OSM), PB+{lim}")
                flags.append("art. 12 k b de la Ord. 4448: altura por el ancho de la calle según la clase de OSM; "
                             "verificar el ancho real")
        full = pb
        # 12 k a) distance to the avenue, where the zone has a gradient of heights in the localidad
        grad = self.gradient.get((zone.lower(), _plain(localidad or "")))
        k = self.r.get("art_12k") or {}
        if grad and len(grad) > 1 and grad[0] < pb:
            d = None
            if self.ave_tree is not None:
                near = [self.avenues[int(j)].distance(g) for j in self.ave_tree.query(g.buffer(k.get("buscar_hasta_m", 400)))]
                d = min(near) if near else None
            if d is not None and d <= k.get("hasta_m", 50):
                target, how = pb0, f"a {d:.0f} m de una avenida: la altura del sector"
            elif d is not None and d <= k.get("intermedia_hasta_m", 100):
                target = (pb0 + grad[0]) // 2
                how = f"a {d:.0f} m de una avenida: intermedia entre PB+{pb0} y PB+{grad[0]}"
            else:
                target = grad[0]
                how = (f"a {d:.0f} m" if d is not None else f"a más de {k.get('buscar_hasta_m', 400)} m") + \
                    f" de una avenida: la mínima de {zone} en la localidad"
            if target < pb:
                pb = target
                notes.append(f"12 k a: {how}, PB+{pb}")
                flags.append("art. 12 k a de la Ord. 4448: escalonamiento por distancia a la avenida (la altura "
                             "intermedia no está definida en el texto: se tomó el promedio)")
        return {"niveles": pb + 1, "niveles_sin_escalonamiento": full + 1, "notas": notes, "flags": flags}

    # ------------------------------------------------------------ footprint
    def _plates(self, g, fronts: dict, row: dict, zone: str, corner: bool, extras: list[float]):
        """Function (extra front setback, left, right) -> footprint area, and the main street's depth."""
        main = max(fronts, key=lambda n: fronts[n])
        rf = _f(row.get("retiro_frente")) or 0.0
        base = _f(row.get("retiro_fondo_base")) or 20.0
        fmin = _f(row.get("retiro_fondo_min"))
        no_rear = corner and zone in ((self.r.get("esquina") or {}).get("sin_fondo") or [])
        residential = zone.upper().startswith("R")
        bands_by_extra, strips, info = {e: [] for e in extras}, [], {}
        u_main = None
        for name in fronts:
            axis = self._axis(name, g)
            if axis is None:
                continue
            d_lm = g.distance(axis)
            origin, u = _direction(g, axis)
            lo, hi = _span(g, origin, u)
            depth = hi - max(lo, d_lm)
            if no_rear:
                rear = 0.0
            else:
                rear = min(max(3.0, (depth - base) / 2), 15.0 if residential else 20.0)
                if fmin is not None:
                    rear = min(rear, fmin)
            if name == main:
                u_main, info = u, {"fondo_m": depth, "retiro_fondo_m": rear, "retiro_frente_m": rf}
            strips.append(axis.buffer(d_lm + 1.5))
            for e in extras:
                ahead = rf + (e if name == main else 0.0)
                if depth - rear > ahead:
                    bands_by_extra[e].append(axis.buffer(d_lm + depth - rear).difference(axis.buffer(d_lm + ahead)))
        if u_main is None:
            return None, info
        base_area = {e: g.intersection(unary_union(b)) if b else Polygon() for e, b in bands_by_extra.items()}
        # side boundaries: the parts of the border off every street that run along the depth of the main street
        perp, c = (-u_main[1], u_main[0]), g.centroid
        near_street = unary_union(strips)
        left, right = [], []
        for poly in getattr(g, "geoms", [g]):
            xs = list(poly.exterior.coords)
            for a, b in zip(xs, xs[1:]):
                seg = LineString([a, b])
                if seg.length < 0.5 or near_street.contains(seg.interpolate(0.5, normalized=True)):
                    continue
                tx, ty = (b[0] - a[0]) / seg.length, (b[1] - a[1]) / seg.length
                if abs(tx * u_main[0] + ty * u_main[1]) < 0.7:
                    continue                    # the rear: already out of the band
                mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                if (mx - c.x) * perp[0] + (my - c.y) * perp[1] < 0:
                    left.append(seg)
                else:
                    right.append(seg)
        left_g, right_g = unary_union(left) if left else None, unary_union(right) if right else None
        cache: dict = {}

        def plate(e: float, lw: float, rw: float) -> float:
            key = (e, lw, rw)
            if key not in cache:
                a = base_area[e]
                if lw > 0 and left_g is not None:
                    a = a.difference(left_g.buffer(lw, cap_style=2))
                if rw > 0 and right_g is not None:
                    a = a.difference(right_g.buffer(rw, cap_style=2))
                cache[key] = a.area
            return cache[key]
        info["dos_laterales"] = left_g is not None and right_g is not None
        return plate, info

    # ------------------------------------------------------------ main
    def calc(self, idx: list[int], zone: str, s: float, localidad: str = "", lots: int = 1) -> dict | None:
        row = self.zones.get(zone)
        if not row or row.get("multifamiliar") == "No" or not idx:
            return None
        parcels = [self.padron.parcels[i] for i in idx]
        g = unary_union([p["g"] for p in parcels])
        fronts: dict[str, float] = {}
        for p in parcels:
            for n, v in p["frentes"].items():
                fronts[n] = fronts.get(n, 0) + v
        fronts = {n: v for n, v in fronts.items() if self.padron.name_geom.get(n) is not None}
        streets = sorted(fronts, key=lambda n: -fronts[n])
        base_out = {"zona": zone, "frente_m": round(sum(fronts.values()), 1), "calles": streets, "radio": "",
                    "pulmon_anexo": "", "lamina_anexo": "", "flags": [], "notas": [], "art": ""}
        if not streets:
            return {**base_out, "alternativa": None, "m2": 0, "fot_efectivo": 0, "tope": "", "permitido": False,
                    "descartadas": ["la parcela no tiene calle frentista en el padrón"]}
        is_corner, width = self.corner(g, fronts)
        a54, tw = self.r.get("art_54") or {}, self.r.get("torres") or {}
        premio = a54.get("zonas_flag", "premio_ley_8912") in (row.get("flags") or "")
        tower = zone in (tw.get("zonas") or [])
        h = self.height(g, zone, row, localidad, fronts)
        fot, fos = _f(row["fot"]), _f(row["fos"]) or 1.0
        dens = _f(row.get("densidad_neta_potencial")) or _f(row.get("densidad_neta"))
        per_hab = self.cfg["productos"].get("m2_por_habitante")
        piso = self.g.get("altura_piso_m", 2.8)
        fas = None
        if self.heights:
            c = g.centroid
            lon, lat = _TO_LL(c.x, c.y)
            cap = self.heights.cap(zone, localidad, lat, lon)
            fas = cap.get("fas") if cap else None

        # required laterals, a share of the lot's width (a corner's shorter side); art. 45 f: none under 11 m
        both = _f(row.get("retiro_bilateral")) or 0.0
        pct, least = _f(row.get("retiro_lateral_pct")), _f(row.get("retiro_lateral_min")) or 0.0
        one = max(least, pct / 100 * width) if pct and width > self.g.get("lateral_sin_retiro_m", 11) else 0.0
        extras = list(a54.get("c_opciones_m") or [0]) if premio else [0]
        plate, info = self._plates(g, fronts, row, zone, is_corner, extras)
        if plate is None:
            return {**base_out, "alternativa": None, "m2": 0, "fot_efectivo": 0, "tope": "", "permitido": False,
                    "descartadas": ["no se pudo ubicar la calle frentista sobre el lote"]}

        def b_side(x: float) -> float:
            if not premio or x < a54.get("b_min_m", 4):
                return 0.0
            return min(a54.get("b_por_m", 0.03) * x, a54.get("b_max_por_lado", 0.15))

        a_from = a54.get("a_desde_m", 10) if lots <= 1 else max(a54.get("a_desde_m", 10), _f(row.get("subdiv_ancho_min")) or 0)
        a = min(a54.get("a_max", 0.25), max(0.0, width - a_from) * a54.get("a_por_m", 0.025)) if premio else 0.0
        opts = list(a54.get("b_opciones_m") or [4, 5]) if premio else []

        def lateral_pairs(levels: int | None) -> list[tuple[float, float]]:
            if tower:
                hh = (levels or 1) * piso
                t = max(tw.get("lateral_min_m", 4), hh / tw.get("lateral_h_div", 10))
                vals = sorted({t} | {x for x in opts if x > t})
                return [(x, y) for x in vals for y in vals]
            if both:
                vals = sorted({both} | {x for x in opts if x > both})
                return [(x, y) for x in vals for y in vals]
            vals = sorted({0.0, one} | set(opts))
            return [(x, y) for x in vals for y in vals if not one or max(x, y) >= one]

        n_base = int(math.floor(tw.get("basamento_m", 7) / piso + 1e-9)) if tower else 0
        d_opts = list(a54.get("d_opciones") or [0]) if premio else [0]
        pmin = self.g.get("planta_min_m2", 190)

        def search(levels: int | None) -> tuple[dict | None, float]:
            best, best_plate = None, 0.0
            for e, (lw, rw), r in product(extras, lateral_pairs(levels), d_opts):
                b = b_side(lw) + b_side(rw)
                c = min(a54.get("c_por_m", 0.03) * e, a54.get("c_max", 0.15)) if premio else 0.0
                d = min(r, a54.get("d_max", 0.10))
                P = min(a54.get("tope", 0.70), a + b + c + d) if premio else 0.0
                fos_cap = fos * (1 - r) if r else fos * (1 + P)
                if fas:
                    fos_cap = min(fos_cap, 1 - fas)
                geo = plate(e, lw, rw)
                top = min(geo, fos_cap * s)
                best_plate = max(best_plate, top)
                if top < pmin:
                    continue
                if levels is None:
                    env = math.inf
                elif tower and levels > n_base:
                    low = min(plate(e, 0.0, 0.0), fos_cap * s)
                    env = low * n_base + top * (levels - n_base)
                else:
                    env = top * levels
                by_fot = fot * (1 + P) * s
                by_dens = dens * (1 + P) * per_hab / 10000 * s if dens and per_hab else math.inf
                m2 = min(by_fot, env, by_dens)
                tope = "FOT" if m2 == by_fot else ("envolvente" if m2 == env else "densidad")
                res = {"m2": m2, "P": P, "a": a, "b": b, "c": c, "d": d, "e": e, "lw": lw, "rw": rw, "r": r,
                       "planta": top, "geo": geo, "tope": tope, "fos_cap": fos_cap}
                if best is None or (round(m2), -P) > (round(best["m2"]), -best["P"]):
                    best = res
            return best, best_plate

        best, max_plate = search(h["niveles"])
        notes = [f"ancho {width:.1f} m" + (" (esquina: lado menor)" if is_corner else ""),
                 f"fondo {info.get('fondo_m', 0):.1f} m, retiro de frente {info.get('retiro_frente_m', 0):g} m, "
                 f"de fondo {info.get('retiro_fondo_m', 0):.1f} m"] + h["notas"]
        flags = list(h["flags"])
        out = {**base_out, "fot_zona": fot, "art": "Código de Zonificación arts. 45, 46 y 54; Ord. 4448/26 arts. 12 k",
               "niveles": h["niveles"], "esquina": is_corner}
        if best is None:
            return {**out, "alternativa": None, "m2": 0, "fot_efectivo": 0, "tope": "", "permitido": False,
                    "notas": notes, "flags": flags,
                    "descartadas": [f"ninguna combinación de retiros deja una planta tipo de {pmin:g} m2 "
                                    f"(la mayor da {max_plate:.0f} m2)"]}
        parts = []
        if premio:
            if best["a"]:
                parts.append(f"a ancho +{best['a']:.1%}")
            if best["b"]:
                parts.append(f"b laterales {best['lw']:g}/{best['rw']:g} m +{best['b']:.0%}")
            if best["c"]:
                parts.append(f"c retiro de frente +{best['e']:g} m +{best['c']:.0%}")
            if best["d"]:
                parts.append(f"d huella {best['r']:.1%} menor que el FOS +{best['d']:.1%}")
        name = (f"art. 54 +{best['P']:.1%} (" + "; ".join(parts) + ")" if parts else
                "art. 54 sin premio" if premio else "zona sin premios del art. 54")
        if not premio and (best["lw"] or best["rw"]):
            notes.append(f"retiros laterales {best['lw']:g}/{best['rw']:g} m")
        if tower:
            notes.append(f"torre con laterales {best['lw']:g}/{best['rw']:g} m sobre basamento de {n_base} niveles")
        if fas:
            flags.append(f"Ord. 4448: {fas:.0%} absorbente (huella hasta {1 - fas:.0%})")
        if lots > 1 and premio:
            flags.append("lote unificado: el inciso a cuenta desde el frente mínimo de la zona (nuevas parcelas)")
        out.update({"alternativa": name, "m2": round(best["m2"]), "fot_efectivo": round(best["m2"] / s, 2) if s else None,
                    "tope": best["tope"], "huella_m2": round(best["planta"]), "premio_art54": round(best["P"], 3),
                    "permitido": True, "descartadas": [], "notas": notes, "flags": flags})
        if h["niveles_sin_escalonamiento"] and h["niveles"] and h["niveles_sin_escalonamiento"] > h["niveles"]:
            full, _ = search(h["niveles_sin_escalonamiento"])
            if full and round(full["m2"]) > out["m2"]:
                out["m2_sin_escalonamiento"] = round(full["m2"])
        return out
