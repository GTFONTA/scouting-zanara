"""Fase 6: calculadora por parcela de los municipios de la Provincia (Tigre y San Fernando, Gonzalo 30/11/2026; Vicente
López, 01/12/2026: premios del C.O.U. 4.3.8 with a base and a table for b, floors of the Code, towers whose laterals
grow above 30 m, patio de manzana 4.4.2 and the 35 m depth of the zones delimited by acera 5.3.1.1).
Same interface as calculadora.Calculadora. Rules in municipios/<slug>/calculadora.yaml (parcela.calculadora_reglas);
FOT, FOS, density and setbacks of each zone from normativa_zonas.csv (San Fernando: setbacks, heights and towers of
the Código 3603/91 in its yaml, premiums of art. 3.20 with their own steps). Described for Tigre:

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


class CalculadoraPBA:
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
        self._blocks: dict = {}

    # ------------------------------------------------------------ interface shared with calculadora.Calculadora
    def available(self, zone: str) -> bool:
        only = self.r.get("zonas_calculadora")              # Vicente López: only the zones whose Code was read
        return zone in self.zones and (not only or bool(re.search(only, zone)))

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
        if self.k12 and kinds and not kinds & set(self.k12.get("clases_avenida") or []) and \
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

    # ------------------------------------------------------------ setbacks of the zone
    def _zone_rules(self, zone: str, row: dict) -> dict:
        """Setbacks of the zone: the columns of normativa_zonas.csv (Tigre) or, where they are empty, the first entry of
        calculadora.yaml 'retiros' whose regex matches the zone (San Fernando)."""
        out = {"frente": _f(row.get("retiro_frente")), "fondo_base": _f(row.get("retiro_fondo_base")),
               "fondo_tope_min": _f(row.get("retiro_fondo_min"))}
        extra = next((v for pat, v in (self.r.get("retiros") or {}).items() if re.search(pat, zone)), None) or {}
        if out["frente"] is None:
            out["frente"] = extra.get("frente")
        if out["fondo_base"] is None:
            out["fondo_base"] = extra.get("fondo_base")
        out.update({k: extra.get(k) for k in ("fondo_min", "sin_tope_fondo", "frente_eje_m", "frente_esquina",
                                              "lateral_uno_m", "lateral_desde_ancho_m", "lateral_voluntario_min_m",
                                              "patio_manzana")})
        return out

    # ------------------------------------------------------------ patio de manzana (Vicente López, C.O.U. 4.4.2)
    def _block(self, g):
        """The manzana around the lot: the parcels of the padrón within 200 m merged across their shared boundaries
        (streets stay as gaps); None without a padrón index."""
        tree = getattr(self.padron, "tree", None)
        if tree is None:
            return None
        key = (round(g.centroid.x), round(g.centroid.y))
        if key not in self._blocks:
            near = [self.padron.parcels[int(j)]["g"] for j in tree.query(g.buffer(200))]
            merged = unary_union([x.buffer(0.6) for x in near]).buffer(-0.6)
            block = next((m for m in getattr(merged, "geoms", [merged]) if m.intersects(g.centroid)), None)
            self._blocks[key] = block
        return self._blocks[key]

    def _patio_x(self, g) -> tuple[float | None, str]:
        """(distance from the municipal line to the patio de manzana, how): regular manzana (4.4.2.3-4: a rectangle
        within 5 degrees whose shorter side is 80-100% of the longer) -> 22,50 m + 0,25 m per whole metre that the mean
        side passes 50 m (no patio under 50 m: inf); irregular or unknown -> None (the lot uses f = 0,5 (L - 20))."""
        p = self.r.get("patio_manzana") or {}
        block = self._block(g)
        if block is None or block.is_empty:
            return None, "manzana no identificada en el padrón: fondo 0,5 (L - 20)"
        rect = block.minimum_rotated_rectangle
        xs = list(rect.exterior.coords)
        a, b = math.dist(xs[0], xs[1]), math.dist(xs[1], xs[2])
        regular = block.area / rect.area >= p.get("rectangulo_min", 0.93) and min(a, b) / max(a, b) >= 0.8
        if not regular:
            return None, f"manzana irregular ({a:.0f} x {b:.0f} m): fondo 0,5 (L - 20) (4.4.2.5)"
        mean = (a + b) / 2
        if mean < p.get("lado_min_m", 50):
            return math.inf, f"manzana regular de {a:.0f} x {b:.0f} m: sin patio de manzana (4.4.2.4 a)"
        x = p.get("base_m", 22.5) + p.get("por_m", 0.25) * math.floor(mean - p.get("lado_min_m", 50))
        return x, f"manzana regular de {a:.0f} x {b:.0f} m: patio a {x:.2f} m de la línea municipal (4.4.2.4)"

    def _street_width(self, name: str) -> float:
        """Width between municipal lines estimated from the OSM class (calculadora.yaml 'ancho_calle_por_clase')."""
        table = self.r.get("ancho_calle_por_clase") or {}
        widths = [table[k] for k in self.kinds.get(name, set()) if k in table]
        return max(widths) if widths else table.get("otra", 15)

    def _rear(self, depth: float, zr: dict, zone: str, corner: bool) -> float:
        esq = self.r.get("esquina") or {}
        if zr.get("patio_manzana"):                 # Vicente López 4.4.2 and 4.4.8: patio de manzana, at least 4 m
            if corner:
                return 0.0                          # 4.4.8.2: no rear on corners (a 16 m2 patio instead)
            least = zr.get("fondo_min") or 4.0
            x = zr.get("_patio_x")
            if x is None:
                return max(least, (depth - 20) / 2)
            return max(least, depth - x)
        if corner and zone in (esq.get("sin_fondo") or []):
            return 0.0
        if corner and esq.get("sin_fondo_fondo_menor_m") and depth < esq["sin_fondo_fondo_menor_m"]:
            return 0.0                          # San Fernando 3.5.1.7 b: under 20 m only the FOS
        base = zr["fondo_base"] if zr["fondo_base"] is not None else 20.0
        if zr.get("sin_tope_fondo"):
            return max(zr.get("fondo_min") or 5.0, (depth - base) / 2)
        rear = min(max(3.0, (depth - base) / 2), 15.0 if zone.upper().startswith("R") else 20.0)
        if zr["fondo_tope_min"] is not None:
            rear = min(rear, zr["fondo_tope_min"])
        return rear

    # ------------------------------------------------------------ footprint
    def _plates(self, g, fronts: dict, zone: str, corner: bool, extras: list[float], rf: float, zr: dict,
                band: tuple[str, float] | None = None):
        """Function (extra front setback, left, right) -> footprint area, and the main street's depth. A corner with
        'frente_esquina' takes that setback on its main street (Vicente López: R2 none on one street, 2 m on the
        other). band (street, depth): plate(..., front=True) gives only the part within that depth of the street."""
        main = max(fronts, key=lambda n: fronts[n])
        bands_by_extra, strips, info = {e: [] for e in extras}, [], {}
        u_main = None
        cut = None
        for name in fronts:
            axis = self._axis(name, g)
            if axis is None:
                continue
            d_lm = g.distance(axis)
            origin, u = _direction(g, axis)
            lo, hi = _span(g, origin, u)
            depth = hi - max(lo, d_lm)
            rear = self._rear(depth, zr, zone, corner)
            rf_n = zr["frente_esquina"] if corner and name == main and zr.get("frente_esquina") is not None else rf
            if name == main:
                u_main, info = u, {"fondo_m": depth, "retiro_fondo_m": rear, "retiro_frente_m": rf_n}
            if band and name == band[0]:
                cut = axis.buffer(d_lm + band[1])
            strips.append(axis.buffer(d_lm + 1.5))
            for e in extras:
                ahead = rf_n + (e if name == main else 0.0)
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

        def plate(e: float, lw: float, rw: float, front: bool = False) -> float:
            key = (e, lw, rw)
            if key not in cache:
                a = base_area[e]
                if lw > 0 and left_g is not None:
                    a = a.difference(left_g.buffer(lw, cap_style=2))
                if rw > 0 and right_g is not None:
                    a = a.difference(right_g.buffer(rw, cap_style=2))
                cache[key] = (a.area, a.intersection(cut).area if cut is not None else a.area)
            return cache[key][1 if front else 0]
        info["dos_laterales"] = left_g is not None and right_g is not None
        info["lados"] = (left_g is not None, right_g is not None)    # a corner has one lateral boundary only
        return plate, info

    # ------------------------------------------------------------ premiums
    def _a(self, width: float, long_side: float | None, zone: str, row: dict, lots: int) -> tuple[float, float]:
        """(a by width, extra on the long side of a corner). 'a_tramos': [{desde, por_m}], each step from its 'desde'
        on (the next one starts where it ends); a lot made of several parcels counts from the zone's minimum width."""
        a54 = self.r.get("art_54") or {}
        steps = a54.get("a_tramos") or [{"desde": a54.get("a_desde_m", 10), "por_m": a54.get("a_por_m", 0.025)}]
        shift = 0.0
        if lots > 1:
            shift = max(0.0, (_f(row.get("subdiv_ancho_min")) or 0) - steps[0]["desde"])
        a = a54.get("a_base", 0.0) if width > steps[0]["desde"] + shift else 0.0   # VL 4.3.8.1 a: 10% over 10 m
        for k, st in enumerate(steps):
            lo = st["desde"] + shift
            hi = steps[k + 1]["desde"] + shift if k + 1 < len(steps) else math.inf
            a += max(0.0, min(width, hi) - lo) * st["por_m"]
        a = min(a54.get("a_max", 0.25), a)
        extra = 0.0
        ex = a54.get("a_esquina_lado_mayor")
        if ex and long_side:
            lmin = next((v for pat, v in (ex.get("longitud_min") or {}).items() if re.search(pat, zone)), None)
            if lmin:
                extra = min(ex.get("max", 0.10), max(0.0, long_side - lmin) * ex.get("por_m", 0.01))
        return a, extra

    def _b(self, x: float, above: float | None = None) -> float:
        """Premium for the separation x from one lateral boundary; above: a tower only earns it past its required
        setback (Vicente López 4.4.9.3). 'b_tabla' [[m, %], ...]: the % of the largest m within x."""
        a54 = self.r.get("art_54") or {}
        if above is not None and x <= above + 1e-9:
            return 0.0
        if a54.get("b_tabla"):
            return max([pct for m, pct in a54["b_tabla"] if m <= x + 1e-9], default=0.0)
        b_min = a54.get("b_min_m", 4)
        if x < b_min:
            return 0.0
        base = a54.get("b_base", a54.get("b_por_m", 0.03) * b_min)
        return min(base + a54.get("b_por_m", 0.03) * (x - b_min), a54.get("b_max_por_lado", 0.15))

    def _premium_share(self, width: float, depth: float | None, s: float, fronts: dict) -> float:
        """Vicente López 4.3.8.2: in an L, T or otherwise irregular lot with front to one street, premiums a, b and c
        count only over front x depth. That share of the lot's area, 1 when it reaches art_54.irregular.desde."""
        irr = (self.r.get("art_54") or {}).get("irregular")
        if not irr or not depth or not s or len(fronts) != 1:
            return 1.0
        share = width * depth / s
        return share if share < irr.get("desde", 0.85) else 1.0

    # ------------------------------------------------------------ main
    def _types(self, zone: str, h: dict, piso: float) -> list[dict]:
        """Building types tried on the lot: the zone's own (Tigre Tc/Tr: a tower over a base), plus a tower
        alternative where calculadora.yaml 'torres_alternativa' has one (San Fernando C1, R1)."""
        tw = self.r.get("torres") or {}
        own = {"nombre": "", "niveles": h["niveles"], "niveles_sin_escalonamiento": h["niveles_sin_escalonamiento"],
               "torre": zone in (tw.get("zonas") or []), "lateral_min": tw.get("lateral_min_m", 4),
               "lateral_h_div": tw.get("lateral_h_div", 10), "n_base": 0, "notas": []}
        if own["torre"]:
            own["n_base"] = int(math.floor(tw.get("basamento_m", 7) / piso + 1e-9))
        out = [own]
        for pat, t in (self.r.get("torres_alternativa") or {}).items():
            if re.search(pat, zone):
                floors = t.get("pisos") or int(math.floor(t["altura_m"] / piso + 1e-9))
                n = max(floors - (1 if t.get("pb_sin_vivienda") else 0), 1)
                lat = t.get("lateral_min_m", 4)
                grow = t.get("lateral_crece") or {}
                if grow:                                 # VL 4.4.9.4: +0,10 m per metre above 30 m, all the way up
                    lat += max(0.0, t["altura_m"] - grow.get("desde_m", 30)) * grow.get("por_m", 0.10)
                out.append({"nombre": f"torre de {t['altura_m']:g} m ({t['fuente']})", "niveles": n,
                            "niveles_sin_escalonamiento": n, "torre": True, "lateral_min": round(lat, 2),
                            "b_solo_exceso": bool(t.get("b_solo_exceso")),
                            "lateral_h_div": None, "n_base": 0, "altura_m": t["altura_m"],
                            "frente_min": t.get("frente_min_m", 0), "frente_h_div": t.get("frente_h_div"),
                            "flag": t.get("flag"),
                            "notas": [f"torre: {n} niveles de vivienda"
                                      + (" (planta baja solo hall)" if t.get("pb_sin_vivienda") else "")]})
                break
        return out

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
        a54 = self.r.get("art_54") or {}
        label = a54.get("nombre", "art. 54")
        base_out = {"zona": zone, "frente_m": round(sum(fronts.values()), 1), "calles": streets, "radio": "",
                    "pulmon_anexo": "", "lamina_anexo": "", "flags": [], "notas": [],
                    "art": self.r.get("articulos", "Código de Zonificación arts. 45, 46 y 54; Ord. 4448/26 arts. 12 k")}
        if not streets:
            return {**base_out, "alternativa": None, "m2": 0, "fot_efectivo": 0, "tope": "", "permitido": False,
                    "descartadas": ["la parcela no tiene calle frentista en el padrón"]}
        is_corner, width = self.corner(g, fronts)
        long_side = max(fronts[streets[0]], fronts[streets[1]]) if is_corner and len(streets) > 1 else None
        premio = a54.get("zonas_flag", "premio_ley_8912") in (row.get("flags") or "") or bool(a54.get("todas_las_zonas"))
        h = self.height(g, zone, row, localidad, fronts)
        fot, fos = _f(row["fot"]), _f(row["fos"]) or 1.0
        dens_ex = None
        dens = _f(row.get("densidad_neta_potencial")) or _f(row.get("densidad_neta"))
        per_hab = self.cfg["productos"].get("m2_por_habitante")
        piso = self.g.get("altura_piso_m", 2.8)
        fas = None
        if self.heights:
            c = g.centroid
            lon, lat = _TO_LL(c.x, c.y)
            cap = self.heights.cap(zone, localidad, lat, lon)
            fas = cap.get("fas") if cap else None
        zr = self._zone_rules(zone, row)
        rf = zr["frente"] or 0.0
        notes_extra, flags = [], list(h["flags"])
        low = " / ".join(streets).lower()
        for ex in self.r.get("excepciones_calle") or []:        # San Fernando C3 frentista a Avellaneda: FOT 1,8
            if re.search(ex["zona"], zone) and re.search(ex["calle"], low):
                if ex.get("fot"):
                    fot = ex["fot"]
                if ex.get("frente") is not None:
                    rf = ex["frente"]
                if ex.get("densidad"):
                    dens_ex = ex["densidad"]
                if ex.get("pb") is not None:                     # Vicente López C1 on Mitre / Laprida: PB+3
                    n = int(ex["pb"]) + 1
                    h = {**h, "niveles": n, "niveles_sin_escalonamiento": n,
                         "notas": [f"PB+{ex['pb']} por la calle"]}
                if ex.get("sin_premios"):                        # C5 on Ugarte (Ord. 18.733/03)
                    premio = False
                if ex.get("flag"):
                    flags.append(ex["flag"])
                notes_extra.append(ex["nota"])
        if dens_ex:
            dens = dens_ex
        if zr.get("patio_manzana") and not is_corner:
            zr["_patio_x"], how = self._patio_x(g)
            notes_extra.append(how)
        if zr.get("frente_eje_m"):                               # C1: at least 7 m from the street's axis
            rf = max(rf, zr["frente_eje_m"] - self._street_width(streets[0]) / 2)
        for tv in self.r.get("frente_por_calle") or []:          # San Fernando 3.3: trama viaria
            if re.search(tv["zonas"], zone) and re.search(tv["calle"], low):
                m = tv["m"] if tv.get("m") is not None else max(0.0, tv["eje_m"] - self._street_width(streets[0]) / 2)
                rf = max(rf, m)
                notes_extra.append(f"retiro por trama viaria {m:g} m (3.3)")

        # required laterals, a share of the lot's width (a corner's shorter side); art. 45 f: none under 11 m
        both = _f(row.get("retiro_bilateral")) or 0.0
        pct, least = _f(row.get("retiro_lateral_pct")), _f(row.get("retiro_lateral_min")) or 0.0
        one = max(least, pct / 100 * width) if pct and width > self.g.get("lateral_sin_retiro_m", 11) else 0.0
        if not pct and zr.get("lateral_uno_m") and width > (zr.get("lateral_desde_ancho_m") or 0):
            one = zr["lateral_uno_m"]                            # VL R1 / T1: 3 m on one side over 15 m of width
        vol_min = zr.get("lateral_voluntario_min_m")             # VL C3: none required, 6 m when made (7.3.3.9)
        band, back_levels = self._acera_band(g, zone, fronts, localidad)
        if band:
            notes_extra.append(f"zona por acera ({band[0]}): altura de {zone} hasta {band[1]:g} m de fondo, "
                               f"{back_levels} niveles detrás (5.3.1.1 b)")
        extras = list(a54.get("c_opciones_m") or [0]) if premio else [0]
        a, a_corner = self._a(width, long_side, zone, row, lots) if premio else (0.0, 0.0)
        d_opts = list(a54.get("d_opciones") or [0]) if premio else [0]
        d_points = a54.get("d_modo") == "puntos"
        pmin = self.g.get("planta_min_m2", 190)
        best_all, max_plate, chosen, plate_info = None, 0.0, None, {}

        for typ in self._types(zone, h, piso):
            rf_t = rf
            if typ.get("frente_h_div"):                          # San Fernando towers: H/4 - D/2, at least the minimum
                rf_t = max(rf, typ["frente_min"], typ["altura_m"] / typ["frente_h_div"]
                           - self._street_width(streets[0]) / 2)
            plate, info = self._plates(g, fronts, zone, is_corner, extras, rf_t, zr, band)
            if plate is None:
                continue
            if not plate_info:
                plate_info = info
            b_ok = premio and (typ["torre"] or one > 0 or both > 0 or bool(vol_min)
                               or not a54.get("b_solo_con_laterales"))
            opts = [x for x in (a54.get("b_opciones_m") or [4, 5]) if not vol_min or typ["torre"] or x >= vol_min] \
                if b_ok else []

            sides = info.get("lados", (True, True))

            def lateral_pairs(levels: int | None, typ=typ, opts=opts, sides=sides) -> list[tuple[float, float]]:
                """Setback pairs (left, right); a side with no lateral boundary (a corner's street side) stays at 0,
                so it earns no premium (b counts separation from an eje divisorio)."""
                pairs = _pairs(levels, typ, opts)
                return sorted({(x if sides[0] else 0.0, y if sides[1] else 0.0) for x, y in pairs})

            def _pairs(levels: int | None, typ: dict, opts: list) -> list[tuple[float, float]]:
                if typ["torre"]:
                    t = typ["lateral_min"]
                    if typ.get("lateral_h_div"):
                        t = max(t, (levels or 1) * piso / typ["lateral_h_div"])
                    vals = sorted({t} | {x for x in opts if x > t})
                    return [(x, y) for x in vals for y in vals]
                if both:
                    vals = sorted({both} | {x for x in opts if x > both})
                    return [(x, y) for x in vals for y in vals]
                vals = sorted({0.0, one} | set(opts))
                return [(x, y) for x in vals for y in vals if not one or max(x, y) >= one]

            k = self._premium_share(width, info.get("fondo_m"), s, fronts) if premio else 1.0

            def search(levels: int | None, typ=typ, plate=plate, lateral_pairs=lateral_pairs,
                       k=k) -> tuple[dict | None, float]:
                best, best_plate = None, 0.0
                n_base = typ["n_base"]
                above = typ["lateral_min"] if typ.get("b_solo_exceso") else None
                for e, (lw, rw), r in product(extras, lateral_pairs(levels), d_opts):
                    b = self._b(lw, above) + self._b(rw, above) if premio else 0.0
                    c = min(a54.get("c_por_m", 0.03) * e, a54.get("c_max", 0.15)) if premio else 0.0
                    d = min(r, a54.get("d_max", 0.10))
                    P = min(a54.get("tope", 0.70), k * (a + a_corner + b + c) + d) if premio else 0.0
                    if r:
                        fos_cap = fos - r if d_points else fos * (1 - r)
                    else:                                        # VL 4.3.2: the FOS never rises, not even with premiums
                        fos_cap = fos if a54.get("fos_fijo") else fos * (1 + P)
                    if fas:
                        fos_cap = min(fos_cap, 1 - fas)
                    geo = plate(e, lw, rw)
                    top = min(geo, fos_cap * s)
                    best_plate = max(best_plate, top)
                    if top < pmin:
                        continue
                    if levels is None:
                        env = math.inf
                    elif typ["torre"] and n_base and levels > n_base:
                        low_ = min(plate(e, 0.0, 0.0), fos_cap * s)
                        env = low_ * n_base + top * (levels - n_base)
                    elif band and back_levels is not None and not typ["torre"]:
                        geo_front = plate(e, lw, rw, True)
                        share = geo_front / geo if geo else 1.0
                        env = top * (share * levels + (1 - share) * min(back_levels, levels))
                    else:
                        env = top * levels
                    by_fot = fot * (1 + P) * s
                    by_dens = dens * (1 + P) * per_hab / 10000 * s if dens and per_hab else math.inf
                    m2 = min(by_fot, env, by_dens)
                    tope = "FOT" if m2 == by_fot else ("envolvente" if m2 == env else "densidad")
                    res = {"m2": m2, "P": P, "a": a, "a_esq": a_corner, "b": b, "c": c, "d": d, "e": e, "lw": lw,
                           "rw": rw, "r": r, "planta": top, "geo": geo, "tope": tope, "fos_cap": fos_cap, "k": k}
                    if best is None or (round(m2), -P) > (round(best["m2"]), -best["P"]):
                        best = res
                return best, best_plate

            best, mp = search(typ["niveles"])
            max_plate = max(max_plate, mp)
            if best is not None and (best_all is None or round(best["m2"]) > round(best_all["m2"])):
                best_all, chosen, plate_info = best, (typ, search), info
        if not plate_info:
            return {**base_out, "alternativa": None, "m2": 0, "fot_efectivo": 0, "tope": "", "permitido": False,
                    "descartadas": ["no se pudo ubicar la calle frentista sobre el lote"]}
        info = plate_info
        notes = [f"ancho {width:.1f} m" + (" (esquina: lado menor)" if is_corner else ""),
                 f"fondo {info.get('fondo_m', 0):.1f} m, retiro de frente {info.get('retiro_frente_m', 0):g} m, "
                 f"de fondo {info.get('retiro_fondo_m', 0):.1f} m"] + h["notas"] + notes_extra
        out = {**base_out, "fot_zona": fot, "niveles": h["niveles"], "esquina": is_corner}
        if best_all is None:
            return {**out, "alternativa": None, "m2": 0, "fot_efectivo": 0, "tope": "", "permitido": False,
                    "notas": notes, "flags": flags,
                    "descartadas": [f"ninguna combinación de retiros deja una planta tipo de {pmin:g} m2 "
                                    f"(la mayor da {max_plate:.0f} m2)"]}
        best, (typ, search) = best_all, chosen
        parts = []
        if premio:
            if best["a"]:
                parts.append(f"a ancho +{best['a']:.1%}")
            if best["a_esq"]:
                parts.append(f"a lado mayor de la esquina +{best['a_esq']:.1%}")
            if best["b"]:
                parts.append(f"b laterales {best['lw']:g}/{best['rw']:g} m +{best['b']:.0%}")
            if best["c"]:
                parts.append(f"c retiro de frente +{best['e']:g} m +{best['c']:.0%}")
            if best["d"]:
                parts.append(f"d huella {best['r']:.1%} menor que el FOS +{best['d']:.1%}")
        name = (f"{label} +{best['P']:.1%} (" + "; ".join(parts) + ")" if parts else
                f"{label} sin premio" if premio else f"zona sin premios del {label}")
        if best["k"] < 1 and (best["a"] or best["a_esq"] or best["b"] or best["c"]):
            notes.append(f"parcela irregular: premios a, b y c sobre frente x fondo, {best['k']:.0%} de la superficie "
                         f"({a54['irregular'].get('articulo', '')})")
            flags.append(a54["irregular"].get("flag", "parcela irregular: verificar la superficie con premio"))
        if typ["nombre"]:
            name = f"{typ['nombre']}, {name}"
            notes += typ["notas"]
            out["niveles"] = typ["niveles"]
            if typ.get("flag"):
                flags.append(typ["flag"])
        if not premio and (best["lw"] or best["rw"]):
            notes.append(f"retiros laterales {best['lw']:g}/{best['rw']:g} m")
        if typ["torre"] and typ["n_base"]:
            notes.append(f"torre con laterales {best['lw']:g}/{best['rw']:g} m sobre basamento de {typ['n_base']} niveles")
        elif typ["torre"]:
            notes.append(f"torre con laterales {best['lw']:g}/{best['rw']:g} m")
        if fas:
            flags.append(f"Ord. 4448: {fas:.0%} absorbente (huella hasta {1 - fas:.0%})")
        if lots > 1 and premio:
            flags.append("lote unificado: el inciso a cuenta desde el frente mínimo de la zona (nuevas parcelas)")
        out.update({"alternativa": name, "m2": round(best["m2"]), "fot_efectivo": round(best["m2"] / s, 2) if s else None,
                    "tope": best["tope"], "huella_m2": round(best["planta"]), "premio_art54": round(best["P"], 3),
                    "permitido": True, "descartadas": [], "notas": notes, "flags": flags})
        if typ["niveles_sin_escalonamiento"] and typ["niveles"] and typ["niveles_sin_escalonamiento"] > typ["niveles"]:
            full, _ = search(typ["niveles_sin_escalonamiento"])
            if full and round(full["m2"]) > out["m2"]:
                out["m2_sin_escalonamiento"] = round(full["m2"])
        return out

    # ------------------------------------------------------------ two zones
    def _acera_band(self, g, zone: str, fronts: dict, localidad: str) -> tuple[tuple[str, float] | None, int | None]:
        """Vicente López 5.3.1.1 b: in a zone delimited by acera (parcela.corredor_frentista) the height of the zone
        reaches only 35 m deep from the street of the strip; behind, the neighbouring zone's. ((street, depth), levels
        behind) when the lot goes deeper than that, else (None, None)."""
        depth_max = (self.r.get("acera") or {}).get("profundidad_m")
        if not depth_max or zone not in ((self.cfg.get("parcela") or {}).get("corredor_frentista") or []) or \
                not getattr(self.padron, "zones", None):
            return None, None
        for name in sorted(fronts, key=lambda n: -fronts[n]):
            axis = self._axis(name, g)
            if axis is None:
                continue
            piece = axis.intersection(g.buffer(25))
            if piece.is_empty or not any(z == zone and geom.intersection(piece.buffer(3)).area > 1
                                         for geom, z in self.padron.zones):
                continue
            back = g.difference(axis.buffer(g.distance(axis) + depth_max))
            if back.area < 20:
                return None, None
            zs = [z for z, _ in self.padron.zone_of(back) if z != zone] if hasattr(self.padron, "zone_of") else []
            other = next((z for z in zs if z in self.zones), None)
            if not other:
                return None, None
            hb = self.height(back, other, self.zones[other], localidad, fronts)
            return (name, depth_max), hb["niveles"]
        return None, None

    def corridor_zone(self, idx: list[int], zones: list[str]) -> tuple[str, str] | None:
        """San Fernando 3.21: the commercial corridors are the parcels 'frentistas a' a street. Of the parcel's zones,
        the corridor zone (parcela.corredor_frentista) whose polygon holds the street the parcel fronts, next to it."""
        wanted = [z for z in zones if z in ((self.cfg.get("parcela") or {}).get("corredor_frentista") or [])]
        if not wanted or not getattr(self.padron, "zones", None):
            return None
        parcels = [self.padron.parcels[i] for i in idx]
        g = unary_union([p["g"] for p in parcels])
        names = {n for p in parcels for n in p["frentes"]}
        for name in sorted(names, key=lambda n: -sum(p["frentes"].get(n, 0) for p in parcels)):
            axis = self.padron.name_geom.get(name)
            if axis is None:
                continue
            piece = axis.intersection(g.buffer(25))
            if piece.is_empty:
                continue
            for geom, z in self.padron.zones:
                if z in wanted and geom.intersection(piece.buffer(3)).area > 1:
                    return z, name
        return None


CalculadoraTigre = CalculadoraPBA
