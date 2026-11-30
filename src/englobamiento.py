"""Fase 6, paso 5: englobamiento. Parcels that together give more m2 of multifamiliar than apart, because joined they
reach a rule a single lot doesn't: the front or surface an alternative asks for (Villa Adelina > 15 m, Ader > 17 m,
Rma5 15 m / 400 m2), the Ra tower premium for unified lots (Art. 1.2.1.3: +10% of FOT per lot, up to +20%, Hm 41 m),
or a footprint that a narrow lot loses to its side setbacks.

Two kinds (PLAN - Fase 6, section 5; Gonzalo, 28/11/2026):
  avisos   two listings with confirmed parcels that are neighbours in the padrón: their own section in the mail.
  lindero  a hit plus a neighbouring parcel on the same street that is not for sale: a line of the hit, only if the
           neighbour can be bought from a single owner. Never a PH: ARBA subparcelas, OpenStreetMap apartment
           buildings or of 3+ floors (data/ph_<slug>.json, tools/fase6_ph.py) and this run's PH / flat listings
           whose pin falls on it. Without any of that, "verificar en Street View que no sea PH".

Each case is reported only if the joined lot gives at least englobamiento.ganancia_min_m2 and
englobamiento.ganancia_min_pct more m2 than the sum of the lots apart (each with its own best alternative).
The neighbour's price is unknown: the incidence assumes it costs the listing's USD per m2 of land.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from shapely.geometry import Point
from shapely.ops import unary_union

from .config import path

COLUMNS = ["englobamiento_tipo", "englobamiento", "englobamiento_m2", "englobamiento_ganancia_m2",
           "englobamiento_incidencia_usd_m2", "englobamiento_con"]

_PH_TYPES = re.compile(r"\bph\b|departamento|depto|duplex|d[uú]plex|triplex|monoambiente|unidad funcional", re.I)


def _f(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


class Englobador:
    def __init__(self, padron, calculadora, normativa: dict, cfg: dict):
        from .padron import _TO_M
        self.padron, self.calc_, self.normativa = padron, calculadora, normativa
        self.e = cfg.get("englobamiento") or {}
        self.min_m2, self.min_pct = self.e.get("ganancia_min_m2", 100), self.e.get("ganancia_min_pct", 0.05)
        self.share = self.e.get("cuota_min_zona", 0.8)
        self._to_m = _TO_M
        self.ph: dict[int, str] = {}
        f = self.e.get("ph_archivo")
        if f and Path(path(f)).exists():
            data = json.loads(Path(path(f)).read_text(encoding="utf-8"))
            sub = data.get("subparcelas") or {}
            for i, p in enumerate(padron.parcels):
                if p["cca"][:42] in sub:
                    self.ph[i] = f"{sub[p['cca'][:42]]} subparcelas en ARBA"
            for lon, lat, kind, levels in data.get("osm") or []:
                for i in self._at(lat, lon):
                    self.ph.setdefault(i, f"edificio {'de departamentos' if kind == 'apartments' else ''}"
                                          f"{f' de {levels} pisos' if levels else ''} en OpenStreetMap".replace("  ", " "))

    def _at(self, lat: float, lon: float) -> list[int]:
        pt = Point(self._to_m(lon, lat))
        return [int(j) for j in self.padron.tree.query(pt) if self.padron.parcels[int(j)]["g"].contains(pt)]

    def add_ph_listings(self, rows: list[dict]) -> None:
        """This run's PH / flat listings (dropped by tipología) mark the parcel under their pin."""
        for r in rows:
            kind = f"{r.get('tipologia') or ''} {r.get('tipologia_portal') or ''}"
            if r.get("lat") is None or not (_PH_TYPES.search(kind) or "tipologia_excluida" in (r.get("motivo_descarte") or "")
                                            and _PH_TYPES.search(r.get("titulo") or "")):
                continue
            for i in self._at(float(r["lat"]), float(r["lon"])):
                self.ph.setdefault(i, "aviso de PH o departamento en la parcela")

    # ------------------------------------------------------------------ calculator on a set of parcels
    def _zone(self, idx: list[int]) -> str | None:
        """The calculator zone of the joined lot: the zone covering at least cuota_min_zona of it."""
        g = unary_union([self.padron.parcels[i]["g"] for i in idx])
        zones = self.padron.zone_of(g)
        if not zones or zones[0][1] < self.share:
            return None
        for row in self.normativa.get(zones[0][0], []):
            if self.calc_.available(row["zona"]):
                return row["zona"]
        return None

    def _m2(self, idx: list[int], zone: str, localidad: str) -> dict:
        s = sum(self.padron.parcels[i]["area"] for i in idx)
        res = self.calc_.calc(sorted(idx), zone, s, localidad, lots=len(idx)) or {}
        res["_s"] = s
        if not res.get("permitido"):
            res["m2"] = 0
        return res

    def gain(self, a: list[int], b: list[int], localidad: str) -> dict | None:
        """Joined vs apart, or None if it doesn't pay (or the lots are in different zones)."""
        zone = self._zone(a + b)
        if not zone or self._zone(a) != zone or self._zone(b) != zone:
            return None
        ra, rb, ru = self._m2(a, zone, localidad), self._m2(b, zone, localidad), self._m2(a + b, zone, localidad)
        apart = ra["m2"] + rb["m2"]
        g = ru["m2"] - apart
        if g < self.min_m2 or g < self.min_pct * max(apart, 1):
            return None
        why = ru.get("alternativa") or ""
        alone = lambda r: r.get("alternativa") or "no cumple (" + "; ".join(r.get("descartadas") or [])[:120] + ")"  # noqa: E731
        return {"zona": zone, "m2_a": ra["m2"], "m2_b": rb["m2"], "m2": ru["m2"], "ganancia": g, "s": ru["_s"],
                "s_a": ra["_s"], "s_b": rb["_s"], "frente": ru.get("frente_m"),
                "detalle": (self.e.get("prefijo") or "") + f"{zone} {why}: {ru['m2']} m2 juntos contra {ra['m2']} + {rb['m2']} por separado "
                           f"(solo: {alone(ra)}; lindero: {alone(rb)}). {ru.get('art') or ''}".strip(),
                "flags": ru.get("flags") or []}

    # ------------------------------------------------------------------ the two kinds
    def listings(self, rows: list[dict]) -> int:
        """Pairs of listings on neighbouring parcels. Annotates both rows; returns the number of pairs."""
        own = {}
        for r in rows:
            # any confirmed listing, also one dropped for its price: joined, the pair may pay
            if r.get("ubicacion_catastral") == "confirmada" and r.get("_idx"):
                own.setdefault(frozenset(r["_idx"]), []).append(r)
        at = {i: k for k in own for i in k}
        seen, n = set(), 0
        for k in own:
            near = {j for i in k for j in self.padron.neighbors(i)} - k
            for other in {at[j] for j in near if j in at} - {k}:
                pair = frozenset((k, other))
                if pair in seen or k & other:
                    continue
                seen.add(pair)
                ra, rb = own[k][0], own[other][0]
                res = self.gain(sorted(k), sorted(other), ra.get("localidad") or "")
                if not res:
                    continue
                n += 1
                price = _f(ra.get("precio_usd")) + _f(rb.get("precio_usd"))
                inc = round(price / res["m2"]) if res["m2"] and price else None
                for me, them in ((own[k], own[other]), (own[other], own[k])):
                    t = them[0]
                    for r in me:
                        r.update(englobamiento_tipo="avisos", englobamiento_m2=res["m2"],
                                 englobamiento_ganancia_m2=res["ganancia"], englobamiento_incidencia_usd_m2=inc,
                                 englobamiento_con=t["id"],
                                 englobamiento=(f"con el aviso de {t.get('direccion') or '?'} (USD {_f(t.get('precio_usd')):,.0f}, "
                                                f"{_f(t.get('superficie_m2')):.0f} m2, {t.get('url')}): {res['detalle']}; "
                                                f"juntos USD {price:,.0f} -> incidencia {inc} USD/m2"
                                                + ("; " + "; ".join(res["flags"]) if res["flags"] else "")))
        return n

    def neighbours(self, rows: list[dict]) -> int:
        """For each hit with a confirmed parcel, the best neighbour on its street that is not for sale."""
        listed = {i for r in rows if r.get("_idx") for i in r["_idx"]}
        n = 0
        for r in rows:
            if r.get("resultado") not in ("oportunidad", "casi", "gran_predio") or r.get("englobamiento_tipo") \
                    or r.get("ubicacion_catastral") != "confirmada" or not r.get("_idx"):
                continue
            a = sorted(r["_idx"])
            streets = {s for i in a for s in self.padron.parcels[i]["frentes"]}
            best = None
            for j in {j for i in a for j in self.padron.neighbors(i)} - set(a) - listed:
                p = self.padron.parcels[j]
                if j in self.ph or p["area"] < 50 or not streets & set(p["frentes"]):
                    continue
                res = self.gain(a, [j], r.get("localidad") or "")
                if res and (best is None or res["ganancia"] > best[1]["ganancia"]):
                    best = (j, res)
            if not best:
                continue
            j, res = best
            p = self.padron.parcels[j]
            price = _f(r.get("precio_usd"))
            extra = price / res["s_a"] * res["s_b"] if res["s_a"] else 0
            inc = round((price + extra) / res["m2"]) if res["m2"] and price else None
            n += 1
            r.update(englobamiento_tipo="lindero", englobamiento_m2=res["m2"], englobamiento_ganancia_m2=res["ganancia"],
                     englobamiento_incidencia_usd_m2=inc, englobamiento_con=p["pda"],
                     englobamiento=(f"con el lindero partida {p['pda']} ({p['area']:.0f} m2, frente "
                                    f"{sum(p['frentes'].values()):.1f} m sobre {', '.join(p['frentes'])}; no está en venta): "
                                    f"{res['detalle']}; si se paga al mismo USD/m2 de terreno, incidencia {inc} USD/m2. "
                                    "Verificar en Street View que sea de un solo dueño (no PH)"
                                    + ("; " + "; ".join(res["flags"]) if res["flags"] else "")))
        return n
