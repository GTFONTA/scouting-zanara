"""Fase 6 (paso 1, todavía sin conectar a la corrida): del aviso a la parcela catastral.

Hasta la Fase 5 la parcela se buscaba solo a <= 10 m del pin (src/catastro.py): si el pin está mal puesto, nunca
se la encuentra. Acá se busca de las dos formas y se comparan:
  A. por el pin: la parcela (o hasta `max_parcelas` linderas) a <= `radio_pin_m` del pin con la superficie del aviso
  B. por la dirección: parcelas con frente sobre la calle del aviso y la superficie del aviso; si el aviso da la
     altura, solo cerca de donde la API Georef ubica esa altura; si da el frente, también tiene que coincidir

Padrón local de parcelas de ARBA (tools/fase6_padron.py). La calle de cada parcela sale de la geometría: las calles
de OpenStreetMap que corren pegadas a su borde (ARBA no trae nombres de calle, y muchas parcelas no tienen ningún
lado marcado FRENTE). El frente sobre cada calle es el largo del borde de la parcela que da a esa calle.

Estados:
  confirmada                A está sobre la calle del aviso, o B tiene una candidata pegada al pin y las demás lejos
  probable_por_direccion    B da una sola parcela que el pin no confirma (sola, la dirección acierta ~4 de 7):
                            si queda lejos del pin, puede ser un pin mal puesto; se revisa a mano
  pin_otra_calle            A encuentra parcela pero no está sobre la calle del aviso, y B no da una sola
  ambigua                   B da varias y el pin no desempata
  sin_parcela               ni A ni B
  sin_calle / sin_superficie
"""

import difflib
import gzip
import json
import re
from collections import defaultdict
from pathlib import Path

import pyproj
import requests
from shapely.geometry import Point, shape
from shapely.ops import nearest_points, transform, unary_union
from shapely.strtree import STRtree

from .locate import _STREET_NOISE, _plain, _street_tokens

_TO_M = pyproj.Transformer.from_crs(4326, 5347, always_xy=True).transform
_TO_DEG = pyproj.Transformer.from_crs(5347, 4326, always_xy=True).transform
GEOREF = "https://apis.datos.gob.ar/georef/api/direcciones"

DEFAULTS = {
    "tolerancia_una_parcela": 0.05,
    "tolerancia_varias_parcelas": 0.03,
    "tolerancia_frente": 0.05,
    "tolerancia_frente_min_m": 0.5,   # "10 x 35" redondea: ±5% de 8,66 m sería menos de medio metro
    "tolerancia_fondo": 0.10,         # fondo medio = superficie / frente: en un lote irregular no es el fondo exacto
    "tolerancia_fondo_min_m": 1.5,
    "max_parcelas": 3,
    "radio_pin_m": 10,           # A: parcela a <= esto del pin (calibrado en src/catastro.py)
    "radio_pin_calle_m": 30,     # A con el pin sobre la calle: lotes de esa calle a <= esto
    "calle_max_m": 20,           # eje de la calle a <= esto del borde de la parcela: la parcela da a esa calle
    "frente_banda_m": 2.5,       # frente = borde de la parcela a <= (distancia mínima + esto) del eje
    "frente_min_m": 4,
    "ventana_altura_m": 200,     # B: candidatas a <= esto de donde Georef ubica la altura del aviso
    "ventana_altura_exacta_m": 100,   # ... si el aviso da el número de puerta (Georef: mediana 49 m, p90 148 m)
    "zona_hueco_m": 30,          # parcela en un hueco del plano vectorizado: zonas a <= esto de su borde (el radio de antes)
    "pin_desempate_m": 40,       # B con varias: la más cercana al pin a <= esto ...
    "pin_otras_m": 150,          # ... y todas las demás a más de esto
    # el pin cae en una parcela de la calle del aviso pero con otra superficie (Gonzalo, 29/11/2026): se toma la
    # única parcela de la calle, en las dos veredas, con la superficie del aviso (±5%) a <= esto del pin
    "radio_misma_cuadra_m": 100,
}


def parse_address(text: str) -> tuple[list[str], int | None]:
    """'Avenida Centenario al 2000' -> (['Avenida Centenario'], 2000); 'Verduga al 1700 Entre A y B' -> (['Verduga'], 1700);
    '3 de Febrero 1400' -> (['3 de Febrero'], 1400); 'Fleming y Paraná' -> (['Fleming', 'Paraná'], None).
    Mercado Libre: 'Lasalle 2641, B1643 Beccar, ...' -> the first comma parts up to the one with the number."""
    chunks = (text or "").replace("\\u002F", "/").split(",")
    t = chunks[0]
    for c in chunks[1:]:
        if re.search(r"[a-zA-Z].*\d", t):
            break
        t += " " + c
    t = re.split(r"\s+(?:entre|e/)\s+", t, flags=re.I)[0]
    m = re.search(r"[a-zA-Z][^\d]*?\b(\d{1,5})\b", t)       # the first number after some letters
    number = int(m.group(1)) if m else None
    street = t[:m.start(1)] if m else t
    street = re.sub(r"\b(al|nro|n°|n)\s*$", " ", street.strip(), flags=re.I)
    parts = [p.strip(" -/.") for p in re.split(r"\s+(?:y|esq\.?|esquina)\s+|/", street, flags=re.I) if p.strip(" -/.")]
    return parts[:2], (number if number and number >= 10 else None)


class Padron:
    def __init__(self, slug: str, calles_geojson: str | Path, root: Path, zonas_geojson: str | Path | None = None,
                 params: dict | None = None):
        self.p = {**DEFAULTS, **(params or {})}
        d = root / "data" / "padron"
        with gzip.open(d / f"{slug}_parcelas.json.gz", "rt", encoding="utf-8") as fh:
            raw = json.load(fh)
        self.parcels = [{"cca": r["cca"], "pda": r["pda"], "area": float(r["area"] or 0), "g": shape(r["geom"]),
                         "frentes": {}} for r in raw if r.get("area")]
        self.tree = STRtree([p["g"] for p in self.parcels])
        self._streets(calles_geojson)
        self._fronts(d / f"{slug}_frentes.json.gz", Path(calles_geojson), d / f"{slug}_lados.json.gz")
        self.zones = None
        if zonas_geojson:
            fc = json.loads(Path(zonas_geojson).read_text(encoding="utf-8"))
            self.zones = [(transform(_TO_M, shape(f["geometry"])).buffer(0), f["properties"]["zona"])
                          for f in fc["features"] if f.get("geometry")]
            self.zone_tree = STRtree([g for g, _ in self.zones])
        self._nb: dict[int, set] = {}

    # ---------- construcción
    def _streets(self, calles_geojson) -> None:
        fc = json.loads(Path(calles_geojson).read_text(encoding="utf-8"))
        lines = defaultdict(list)
        for f in fc["features"]:
            name = (f["properties"].get("nombre") or "").strip()
            if name and f.get("geometry"):
                lines[name].append(transform(_TO_M, shape(f["geometry"])))
        self.name_geom = {n: unary_union(g) for n, g in lines.items()}
        self.name_tokens = {n: _street_tokens(n) for n in self.name_geom}

    FRONTS_VERSION = 3

    def _fronts(self, cache: Path, calles: Path, lados: Path) -> None:
        """parcel -> {street: front length}. Computed once and kept next to the padrón (a few minutes).

        Which streets a parcel fronts comes from the geometry (OSM street axis within `calle_max_m` of its border).
        The length on each: ARBA's FRENTE sides when the parcel has them (they match what listings state: 17,48 =
        17,48), else the border segments parallel to that street and closest to it (the whole border near the street
        also counts a few meters of each side: +4-5 m, seen on 26 listings, 28/11/2026)."""
        key = [self.FRONTS_VERSION, self.p["calle_max_m"], self.p["frente_banda_m"], self.p["frente_min_m"]]
        if cache.exists() and cache.stat().st_mtime >= max(calles.stat().st_mtime, lados.stat().st_mtime):
            with gzip.open(cache, "rt", encoding="utf-8") as fh:
                saved = json.load(fh)
            if saved.get("p") == key:
                by_cca = {p["cca"]: p for p in self.parcels}
                for cca, fr in saved["frentes"].items():
                    if cca in by_cca:
                        by_cca[cca]["frentes"] = fr
                self._index_streets()
                return
        dmax, band, fmin = self.p["calle_max_m"], self.p["frente_banda_m"], self.p["frente_min_m"]
        near: dict[int, dict[str, float]] = defaultdict(dict)         # parcel -> street -> distance
        for name, line in self.name_geom.items():
            for j in self.tree.query(line.buffer(dmax)):
                d = self.parcels[int(j)]["g"].distance(line)
                if d <= dmax:
                    near[int(j)][name] = d
        with gzip.open(lados, "rt", encoding="utf-8") as fh:
            sides = defaultdict(list)
            for s in json.load(fh):
                if s["tdl"] == "FRENTE" and s.get("lzn"):
                    sides[s["cca"]].append((Point(s["xy"]), float(s["lzn"])))
        for i, streets in near.items():
            p = self.parcels[i]
            arba = defaultdict(float)
            for pt, length in sides.get(p["cca"], []):
                name = min(streets, key=lambda n: self.name_geom[n].distance(pt))
                if self.name_geom[name].distance(pt) <= dmax + 5:
                    arba[name] += length
            for name, d in streets.items():
                # where ARBA marks the parcel's FRENTE sides, only those count: the geometric fallback would also take
                # the side of a lot next to a corner as a front on the side street (Haedo 1700: its 30 m side on
                # Haedo, front on Riobamba; 29/11/2026)
                length = arba.get(name, 0.0) if arba else _parallel_front(p["g"], self.name_geom[name], d + band)
                if length >= fmin:
                    p["frentes"][name] = round(length, 2)
        with gzip.open(cache, "wt", encoding="utf-8") as fh:
            json.dump({"p": key, "frentes": {p["cca"]: p["frentes"] for p in self.parcels if p["frentes"]}},
                      fh, ensure_ascii=False, separators=(",", ":"))
        self._index_streets()

    def _index_streets(self) -> None:
        self.on_street: dict[str, set] = defaultdict(set)
        for i, p in enumerate(self.parcels):
            for name in p["frentes"]:
                self.on_street[name].add(i)

    # ---------- consultas
    def street_names(self, text: str) -> list[str]:
        """OSM names for the street in `text`. OSM names the same street several ways ('Segurola' / 'Saturnino Segurola'),
        so every name that contains the text, or is contained in it, counts."""
        q = _street_tokens(text)
        if not q:
            return []
        hit = [n for n, t in self.name_tokens.items() if t and (q <= t or (t <= q and len(" ".join(t)) >= 4))]
        if not hit:
            j = " ".join(sorted(q))
            hit = [n for n, t in self.name_tokens.items()
                   if t and difflib.SequenceMatcher(None, j, " ".join(sorted(t))).ratio() >= 0.85]
        return hit

    def neighbors(self, i: int) -> set:
        if i not in self._nb:
            a = self.parcels[i]["g"].buffer(0.5)
            self._nb[i] = {int(j) for j in self.tree.query(a) if int(j) != i
                           and a.intersection(self.parcels[int(j)]["g"].buffer(0.5)).area > 2}
        return self._nb[i]

    def front_on(self, idxs, names) -> float:
        return sum(v for i in idxs for n, v in self.parcels[i]["frentes"].items() if n in names)

    def dims_ok(self, c: dict, names, front: float, depth: float | None) -> bool:
        """The candidate's front on the listing's street (or one of its fronts, or all of them: a corner lot may state
        either) matches the stated front; and its mean depth (area / that front) the stated depth, if any."""
        own = [v for i in c["idx"] for n, v in self.parcels[i]["frentes"].items()]
        fronts = {self.front_on(c["idx"], names), sum(own), *own} - {0}
        tol_f = max(self.p["tolerancia_frente"] * front, self.p["tolerancia_frente_min_m"])
        hits = [v for v in fronts if abs(v - front) <= tol_f]
        if not hits:
            return False
        if not depth:
            return True
        tol_d = max(self.p["tolerancia_fondo"] * depth, self.p["tolerancia_fondo_min_m"])
        return any(abs(c["area"] / v - depth) <= tol_d for v in hits)

    def _groups(self, base: set, s: float, same_street: set | None) -> list[dict]:
        """Single parcels of `base`, or groups of adjacent parcels of about `s` m2. With `same_street`, a parcel joins a
        group only if it fronts that street or no street at all (the back of an L-shaped lot)."""
        t1, tn, mx = self.p["tolerancia_una_parcela"], self.p["tolerancia_varias_parcelas"], self.p["max_parcelas"]
        out, seen = [], set()
        level = [frozenset([i]) for i in base if self.parcels[i]["area"] <= s * (1 + t1)]
        for size in range(1, mx + 1):
            grown = []
            for grp in level:
                if grp in seen:
                    continue
                seen.add(grp)
                area = sum(self.parcels[i]["area"] for i in grp)
                err = abs(area - s) / s
                if err <= (t1 if size == 1 else tn):
                    out.append({"idx": sorted(grp), "area": area, "error": err})
                if size < mx and area < s * (1 - tn):
                    # without the listing's street (pin search), the group's own streets: one lot never spans parcels
                    # facing different streets (Centenario al 2000: a parcel on Centenario + two on Garibaldi)
                    ref = same_street if same_street is not None else                         {n for i in grp for n in self.parcels[i]["frentes"]}
                    grown += [grp | {j} for i in grp for j in self.neighbors(i) - grp
                              if self.parcels[j]["area"] < s
                              and (not self.parcels[j]["frentes"] or not ref
                                   or ref & set(self.parcels[j]["frentes"]))]
            level = grown
        singles = {c["idx"][0] for c in out if len(c["idx"]) == 1}   # a group holding a matching parcel: same lot
        return [c for c in out if len(c["idx"]) == 1 or not singles & set(c["idx"])]

    def by_pin(self, lat: float, lon: float, s: float, names: list[str] | None = None) -> dict | None:
        """Parcel(s) at the pin. A pin on the street itself (the portal geocoded the address: ~1 in 7 listings) is
        inside no parcel: then the lots on the listing's street up to `radio_pin_calle_m` away."""
        pin = Point(_TO_M(lon, lat))
        radius, street = self.p["radio_pin_m"], None
        if names and not any(self.parcels[int(j)]["g"].contains(pin) for j in self.tree.query(pin)):
            radius, street = self.p["radio_pin_calle_m"], set(names)
        base = {int(j) for j in self.tree.query(pin.buffer(radius))
                if (d := self.parcels[int(j)]["g"].distance(pin)) <= self.p["radio_pin_m"]
                or (street is not None and d <= radius and street & set(self.parcels[int(j)]["frentes"]))}
        cands = self._groups(base, s, None)
        for c in cands:
            c["g"] = unary_union([self.parcels[i]["g"] for i in c["idx"]])
            c["dist_pin"] = c["g"].distance(pin)
        cands.sort(key=lambda c: c["dist_pin"] + 40 * (len(c["idx"]) - 1) + 300 * c["error"])
        return cands[0] if cands else None

    def by_address(self, names: list[str], s: float, window=None) -> list[dict]:
        base = set().union(*(self.on_street.get(n, set()) for n in names)) if names else set()
        if window is not None:
            base = {i for i in base if self.parcels[i]["g"].intersects(window)}
        cands = self._groups(base, s, set(names))
        for c in cands:
            c["g"] = unary_union([self.parcels[i]["g"] for i in c["idx"]])
        return cands

    def zone_of(self, geom) -> list[tuple[str, float]]:
        """Zones the parcel falls in, with the share of its area (largest first)."""
        if not self.zones:
            return []
        shares = defaultdict(float)
        for j in self.zone_tree.query(geom):
            g, z = self.zones[int(j)]
            a = g.intersection(geom).area
            if a > 0:
                shares[z] += a / geom.area
        return sorted(((z, round(v, 3)) for z, v in shares.items() if v >= 0.01), key=lambda t: -t[1])

    def _size_lead(self, pin, names: list[str], s: float) -> dict | None:
        """The parcel under the pin, on the listing's street, whose surface doesn't match the listing's (plan Fase 6,
        duda 2: "posible superficie mal cargada", one of the errors we look for). Only a lead: never confirmed."""
        for j in self.tree.query(pin):
            p = self.parcels[int(j)]
            if p["g"].contains(pin) and set(names) & set(p["frentes"]):
                err = p["area"] / s - 1
                # a parcel much smaller than the listing is usually one of several parcels of the lot (or a PH unit),
                # and one several times bigger a gated estate or an undivided block: only from -30% to +100%
                if abs(err) > self.p["tolerancia_una_parcela"] and -0.30 <= err <= 1.0:
                    return {"partida": p["pda"], "superficie": round(p["area"]), "error": round(err, 3), "idx": int(j)}
                return None
        return None

    def _same_block(self, r: dict, lead: dict, names: list[str], s: float, pin) -> dict | None:
        """Plan Fase 6, duda 2 (Gonzalo, 29/11/2026): the pin falls in a parcel of the listing's street whose surface
        doesn't match. If the listing's surface is its covered area, the pin's parcel is the lot. Otherwise the one
        parcel (single parcels first, then groups) of that street, both sides, within radio_misma_cuadra_m of the
        pin with the listing's surface (and front, if stated). None (revisar a mano) if there is none or several."""
        if r.get("superficie_es_cubierta"):
            p = self.parcels[lead["idx"]]
            return {"idx": [lead["idx"]], "area": p["area"], "error": abs(p["area"] - s) / s, "g": p["g"],
                    "via": f"la superficie del aviso ({s:.0f} m2) es la cubierta: se toma la parcela del pin "
                           f"({p['area']:.0f} m2)", "superficie_cubierta": True}
        cands = self.by_address(names, s, pin.buffer(self.p["radio_misma_cuadra_m"]))
        front, depth = r.get("frente_aviso_m"), r.get("fondo_aviso_m")
        if front:
            cands = [c for c in cands if self.dims_ok(c, names, front, depth)]
        pick = [c for c in cands if len(c["idx"]) == 1] or cands
        if len(pick) != 1:
            return None
        c = pick[0]
        c["via"] = (f"el pin cae en la partida {lead['partida']} ({lead['superficie']} m2), se toma la única parcela "
                    f"de la misma calle con la superficie del aviso, a {c['g'].distance(pin):.0f} m del pin")
        return c

    def match(self, r: dict, georef_pts: list[tuple[float, float]] | None = None, use_pin: bool = True) -> dict:
        """The parcel behind listing `r` (direccion, superficie_m2, frente_aviso_m, lat/lon). georef_pts: (lat, lon) of
        the listing's street number (API Georef). use_pin=False: only the address (to measure B alone)."""
        s = r.get("superficie_m2")
        parts, number = parse_address(r.get("direccion") or "")
        names = sorted({n for p in parts for n in self.street_names(p)})
        out = {"estado": None, "calles": names, "altura": number, "candidatas": 0}
        if not s or s <= 0:
            return {**out, "estado": "sin_superficie"}
        pin_ok = use_pin and r.get("lat") and r.get("lon")
        a = self.by_pin(r["lat"], r["lon"], s, names) if pin_ok else None
        a_on_street = bool(a) and (not names or bool(set(names) & {n for i in a["idx"] for n in self.parcels[i]["frentes"]}))
        out["pin_encuentra"] = bool(a)
        out["pin_sobre_calle"] = a_on_street if a else None

        b = []
        if names:
            window = None
            if georef_pts:
                # "Lamadrid 1663" is a door number; "Lamadrid al 1600" or "1600" only the block
                exact = number and number % 100 and not re.search(r"\bal\s+\d", r.get("direccion") or "", re.I)
                radius = self.p["ventana_altura_exacta_m"] if exact else self.p["ventana_altura_m"]
                out["altura_exacta"] = bool(exact)
                window = unary_union([Point(_TO_M(lon, lat)).buffer(radius) for lat, lon in georef_pts])
            b = self.by_address(names, s, window)
            out["ventana"] = "altura" if window is not None else "calle"
            if window is not None and not b:        # Georef misses the block ~8% of the time: whole street
                b = self.by_address(names, s)
                out["ventana"] = "calle (nada cerca de la altura)"
            front, depth = r.get("frente_aviso_m"), r.get("fondo_aviso_m")
            if front:
                # the stated front (and depth) narrow the lot a lot: inside the block window first, and if nothing
                # fits there, along the whole street (Georef misses some blocks)
                out["candidatas_sin_frente"] = len(b)
                fit = [c for c in b if self.dims_ok(c, names, front, depth)]
                if not fit and window is not None:
                    fit = [c for c in self.by_address(names, s) if self.dims_ok(c, names, front, depth)]
                    if fit:
                        out["ventana"] = "calle (por frente y fondo)"
                b = fit
                out["filtro_medidas"] = "frente y fondo" if depth else "frente"
        pin = Point(_TO_M(r["lon"], r["lat"])) if r.get("lat") and r.get("lon") else None
        for c in b:
            c["dist_pin"] = c["g"].distance(pin) if pin is not None else None
        b.sort(key=lambda c: (c["dist_pin"] if c["dist_pin"] is not None else 1e9, len(c["idx"]), c["error"]))
        out["candidatas"] = len(b)
        out["partidas_candidatas"] = [[self.parcels[i]["pda"] for i in c["idx"]] for c in b[:10]]
        # Street View in front of each candidate (the point of its border closest to the listing's street), to tell
        # them apart by eye against the listing's photos
        views = []
        for c in b[:5]:
            street = unary_union([self.name_geom[n] for n in names if n in self.name_geom])
            pt = nearest_points(c["g"].boundary, street)[0] if not street.is_empty else c["g"].centroid
            lon, lat = _TO_DEG(pt.x, pt.y)
            views.append(f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={lat:.6f},{lon:.6f}")
        out["street_view_candidatas"] = views

        if pin_ok and names and not (a and a_on_street):
            out["superficie_distinta"] = self._size_lead(Point(_TO_M(r["lon"], r["lat"])), names, s)
        near_pin = bool(b) and bool(pin_ok) and b[0]["dist_pin"] <= self.p["pin_desempate_m"]
        lead = out.get("superficie_distinta")
        if a and a_on_street:
            best, out["estado"] = a, "confirmada"
        elif near_pin and all(c["dist_pin"] > self.p["pin_otras_m"] for c in b[1:]):
            best, out["estado"] = b[0], "confirmada"          # the address and the pin agree on one lot
        elif lead and (fix := self._same_block(r, lead, names, s, Point(_TO_M(r["lon"], r["lat"])))):
            best, out["estado"] = fix, "confirmada"
            out["confirmacion"], out["superficie_cubierta"] = fix["via"], bool(fix.get("superficie_cubierta"))
        elif len(b) == 1:
            # the address alone points to one lot, but on its own it's right ~4 times in 7 (validation 28/11/2026):
            # a lead to check by hand, never taken as the lot
            best, out["estado"] = b[0], "probable_por_direccion"
        elif a:
            best, out["estado"] = a, "pin_otra_calle" if names else "confirmada_sin_calle"
        elif b:
            return {**out, "estado": "ambigua"}
        else:
            return {**out, "estado": "sin_calle" if not names else "sin_parcela"}
        c = best["g"].centroid
        lon, lat = _TO_DEG(c.x, c.y)
        fronts = defaultdict(float)
        for i in best["idx"]:
            for n, v in self.parcels[i]["frentes"].items():
                fronts[n] += v
        out.update({
            "partidas": [self.parcels[i]["pda"] for i in best["idx"]],
            "idx": list(best["idx"]),
            "superficie_catastro": round(best["area"]), "error_superficie": round(best["error"], 3),
            "frente_catastro": round(sum(fronts.values()), 2),
            "frentes_catastro": {n: round(v, 1) for n, v in sorted(fronts.items(), key=lambda t: -t[1])},
            "dist_pin_m": round(best["g"].distance(pin)) if pin is not None else None,
            "lat_catastro": lat, "lon_catastro": lon, "zonas_parcela": self.zone_of(best["g"]),
        })
        if not out["zonas_parcela"] and self.zones:
            # the parcel falls in a hole of the vectorized plan (streets, borders): the zones touching its border
            near = self.p["zona_hueco_m"]
            out["zonas_cerca_parcela"] = sorted({self.zones[int(j)][1] for j in self.zone_tree.query(best["g"].buffer(near))
                                                 if self.zones[int(j)][0].distance(best["g"]) <= near})
        return out



def _parallel_front(poly, street, max_d: float, max_angle: float = 35) -> float:
    """Length of the border segments of `poly` that run along `street` (midpoint within max_d of its axis and at
    most max_angle degrees off its direction): the front, without the bits of the side borders near the street."""
    import math
    from shapely.geometry import LineString
    from shapely.ops import nearest_points
    lines = list(street.geoms) if hasattr(street, "geoms") else [street]
    rings = [g.exterior for g in (poly.geoms if hasattr(poly, "geoms") else [poly])]
    total = 0.0
    for ring in rings:
        pts = list(ring.coords)
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            seg = LineString([(x1, y1), (x2, y2)])
            if seg.length < 0.5:
                continue
            mid = seg.interpolate(0.5, normalized=True)
            line = min(lines, key=lambda ln: ln.distance(mid))
            if line.distance(mid) > max_d:
                continue
            q = nearest_points(line, mid)[0]
            t = line.project(q)
            a, b = line.interpolate(max(t - 2, 0)), line.interpolate(min(t + 2, line.length))
            ang_street = math.atan2(b.y - a.y, b.x - a.x)
            ang_seg = math.atan2(y2 - y1, x2 - x1)
            diff = abs((math.degrees(ang_seg - ang_street) + 90) % 180 - 90)
            if diff <= max_angle:
                total += seg.length
    return total

def generic_pins(rows: list[dict], min_streets: int = 3) -> set[tuple[float, float]]:
    """Pins a publisher reuses for listings on `min_streets` or more different streets (a default office pin, not the
    lot): not trusted. Two streets are a corner lot told both ways; a typo ('Velez Sarfield') is the same street.
    rows: dicts with lat, lon, direccion."""
    by_pin = defaultdict(list)
    for r in rows:
        if r.get("lat") and r.get("lon"):
            parts, _ = parse_address(r.get("direccion") or "")
            name = " ".join(sorted(_street_tokens(parts[0]))) if parts else ""
            if name:
                by_pin[(round(float(r["lat"]), 5), round(float(r["lon"]), 5))].append(name)
    out = set()
    for k, names in by_pin.items():
        distinct: list[str] = []
        for n in names:
            if not any(n == d or difflib.SequenceMatcher(None, n, d).ratio() >= 0.8 or set(n.split()) & set(d.split())
                       for d in distinct):
                distinct.append(n)
        if len(distinct) >= min_streets:
            out.add(k)
    return out


def georef_batch(addresses: list[str], departamento: str, provincia: str, cache: dict,
                 session: requests.Session | None = None) -> dict:
    """Street number -> (lat, lon) points from the API Georef (Estado nacional), 500 per request; cached."""
    todo = sorted({a for a in addresses if a and a not in cache})
    session = session or requests.Session()
    for k in range(0, len(todo), 500):
        chunk = todo[k:k + 500]
        body = {"direcciones": [{"direccion": a, "departamento": departamento, "provincia": provincia, "max": 5}
                                for a in chunk]}
        resp = session.post(GEOREF, json=body, timeout=120)
        resp.raise_for_status()
        for a, res in zip(chunk, resp.json()["resultados"]):
            cache[a] = [(d["ubicacion"]["lat"], d["ubicacion"]["lon"]) for d in res.get("direcciones", [])
                        if d.get("ubicacion", {}).get("lat") is not None]
    return cache


def georef_query(r: dict) -> str | None:
    """'centenario 2000' for the API Georef (noise words like 'avenida' make it fail), or None without a number."""
    parts, number = parse_address(r.get("direccion") or "")
    if not parts or not number:
        return None
    words = [w for w in re.sub(r"[^a-z0-9 ]", " ", _plain(parts[0])).split() if w not in _STREET_NOISE]
    return f"{' '.join(words)} {number}" if words else None


def apply_parcel(r: dict, m: dict, fot, share_min: float) -> bool:
    """Put the parcel found for listing `r` into its row. Only a confirmed parcel changes the zone (and the front);
    any other state just says why the lot couldn't be confirmed. True if the zone now comes from the parcel.
    fot: zone name -> FOT or None (Locator.fot)."""
    r["ubicacion_catastral"] = m["estado"]
    r["candidatas_catastro"] = m.get("candidatas")
    if m["estado"] != "confirmada":
        if m["estado"] in ("ambigua", "probable_por_direccion", "pin_otra_calle"):
            r["street_view_candidatas"] = " ".join(m.get("street_view_candidatas") or [])
        lead = m.get("superficie_distinta")
        if lead:
            r["superficie_distinta_catastro"] = (f"el pin cae en la partida {lead['partida']}, sobre la calle del aviso, "
                                                 f"con {lead['superficie']} m2 ({lead['error']:+.0%} contra el aviso)")
            r.setdefault("alertas", []).append("posible_superficie_mal_cargada")
        return False
    if m.get("confirmacion"):                      # duda 2 (Gonzalo, 29/11/2026): found by surface on the same block
        r.setdefault("alertas", []).append(f"parcela_por_superficie_en_la_cuadra ({m['confirmacion']})")
        if m.get("superficie_cubierta"):
            r["superficie_aviso_m2"] = r.get("superficie_m2")
            r["superficie_m2"], r["superficie_fuente"] = m["superficie_catastro"], "catastro (el aviso daba la cubierta)"
    zones = m.get("zonas_parcela") or []
    r["zonas_parcela"] = "; ".join(f"{z} {s:.0%}" for z, s in zones)
    r["partidas_catastro"] = " ".join(m["partidas"])
    r["_idx"] = m.get("idx")                       # padrón parcels, for the calculator (calculadora.py)
    r["superficie_catastro_m2"] = m["superficie_catastro"]
    used = [(z, s) for z, s in zones if s >= share_min and fot(z) is not None]
    if not used and m.get("zonas_cerca_parcela"):
        # a hole of the vectorized plan: every zone touching the parcel's border, as candidates (never lose one)
        used = [(z, 0.0) for z in m["zonas_cerca_parcela"] if fot(z) is not None]
        r["zonas_parcela"] = "hueco del plano; zonas en el borde: " + ", ".join(m["zonas_cerca_parcela"])
        r.setdefault("alertas", []).append("parcela_en_hueco_del_plano")
    if not used:
        # nothing near either: the lot is known but not its zone; the pin's rule, and the hit goes to "revisar"
        r["ubicacion_catastral"] = "confirmada_sin_zona"
        r.setdefault("alertas", []).append("parcela_fuera_de_la_capa_de_zonas")
        return False
    names = [z for z, _ in used]
    best = max(names, key=lambda z: fot(z))
    total = sum(s for _, s in used)
    if len(used) > 1 and total > 0:
        # C.O.U. 1.1.2.3 and 1.2.2.7 D: each zone's indicators only on its part of the parcel (evaluate.py prorates).
        # Zone limits run along street axes (Art. 2.1.2), so a share below share_min is taken as a drawing error of
        # the vectorized plan and goes to the other zones in proportion
        r["cuotas_zona"] = ",".join(f"{z}:{s / total:.3f}" for z, s in used)
    r.update({
        "zona": used[0][0], "fot_zona": fot(used[0][0]),
        "zonas_candidatas": ",".join(sorted(names)), "zonas_cercanas": ",".join(sorted(set(names) - {used[0][0]})),
        # flags.borde_de_zona: with 0 it flags "predio en dos zonas" only if zonas_cercanas (the parcel's other
        # zones) has one with other rules; None would mean "unknown" and always flag it
        "distancia_borde_m": 0,
        "zona_fot_usado": best, "fot_usado": fot(best), "fot_fuente": "parcela",
        "lat_usada": m["lat_catastro"], "lon_usada": m["lon_catastro"],
    })
    return True
