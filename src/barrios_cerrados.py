"""Gated neighbourhoods (barrios cerrados / clubes de campo): a lot there only serves for one house.

Gonzalo, 12/12/2026: in a barrio cerrado no product counts (flats, several houses or lots, gran predio), unless the
listing says explicitly that it is a macrolote or that it is enabled for multifamiliar. Then it is evaluated as usual
and flagged "verificar el reglamento del barrio".

A listing is in a barrio cerrado when (any of):
  - its pin (exacta or geocodificada, never a generic pin) is at least poligono_margen_m inside an OSM polygon of
    municipios/<slug>/barrios_cerrados.geojson, and the lot is smaller than poligono_sup_max_m2
  - the portal's barrio field names one of the list (municipios/<slug>/barrios_cerrados.yaml, whole words)
  - the title or the address names one after "barrio", "country", "club de campo", "Nordelta" or "Villanueva"
  - the title or the address says "barrio cerrado", "barrio privado", "country", "club de campo", "barrio náutico"
Config: productos.barrios_cerrados (lista, geojson, patron_texto, patron_habilitado); absent = off.
"""

import json
import re
import unicodedata

import pyproj
import yaml
from shapely.geometry import Point, shape
from shapely.ops import transform

from .config import path

_TO_M = pyproj.Transformer.from_crs(4326, 5347, always_xy=True).transform
_COMMON = {"san", "santa", "santo", "el", "la", "los", "las", "lomas", "villa", "barrio"}
_NOISE = re.compile(r"\b(barrio|b[°º]|bo|cerrado|privado|nautico|country|club de campo)\b")


def plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("°", " ").replace("º", " ")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def short(name: str) -> str:
    """'Barrio Náutico San Juan' -> 'san juan' (the name as the list writes it)."""
    return " ".join(_NOISE.sub(" ", plain(name)).split())


class BarriosCerrados:
    def __init__(self, cfg: dict):
        c = (cfg.get("productos") or {}).get("barrios_cerrados") or {}
        self.on = bool(c.get("lista"))
        if not self.on:
            return
        data = yaml.safe_load(path(c["lista"]).read_text(encoding="utf-8"))
        self.names = sorted({short(n) for n in data.get("nombres") or [] if short(n)}, key=len, reverse=True)
        alt = "|".join(re.escape(n) for n in self.names)
        self.in_field = re.compile(rf"\b({alt})\b")
        self.in_text = re.compile(rf"\b(?:barrio|b|bo|country|club de campo|nordelta|villanueva)\s+"
                                  rf"(?:(?:cerrado|privado|nautico|eco nautico|econautico)\s+)*({alt})\b"
                                  rf"|\b({alt})\s+(?:nordelta|villanueva|villa nueva)\b")    # "en Puentes, Nordelta"
        # names that can't be a street or a town (two words or more, not "San X" / "Los X"): anywhere in the title or
        # the address ("Terreno Doble en Marinas H", "Venta Casa Isla del Este")
        own = [n for n in self.names if (len(n.split()) >= 2 and n.split()[0] not in _COMMON)
               or n in (c.get("nombres_sueltos") or [])]
        self.anywhere = re.compile(rf"\b({'|'.join(re.escape(n) for n in own)})\b") if own else None
        self.text = re.compile(c["patron_texto"], re.I)
        self.enabled = re.compile(c["patron_habilitado"], re.I)
        self.enabled_desc = re.compile(c.get("patron_habilitado_descripcion") or c["patron_habilitado"], re.I)
        # a pin near the polygon's edge, or a big lot, may be just outside (OSM draws San Rafael up to Ruta 26): there
        # only the name or the text count
        self.margin = c.get("poligono_margen_m", 25)
        self.sup_max = c.get("poligono_sup_max_m2", 3000)
        self.polys = []
        gj = path(c["geojson"]) if c.get("geojson") else None
        if gj and gj.exists():
            fc = json.loads(gj.read_text(encoding="utf-8"))
            self.polys = [(f["properties"]["nombre"], transform(_TO_M, shape(f["geometry"]))) for f in fc["features"]]

    def detect(self, r: dict) -> str:
        """Why the listing is in a barrio cerrado ('' if it isn't): 'poligono OSM X', 'barrio del portal X', ..."""
        if not self.on:
            return ""
        lat, lon = r.get("lat_usada"), r.get("lon_usada")
        if lat is not None and r.get("flag_confianza") in ("exacta", "geocodificada") and not r.get("pin_generico") \
                and (r.get("superficie_m2") or 0) < self.sup_max:
            p = Point(_TO_M(float(lon), float(lat)))
            for name, g in self.polys:
                if g.contains(p) and g.boundary.distance(p) >= self.margin:
                    return f"polígono OSM {name}"
        m = self.in_field.search(plain(r.get("barrio") or ""))
        if m:
            return f"barrio del portal: {m.group(1)}"
        text = f"{r.get('titulo') or ''} | {r.get('direccion') or ''}"
        m = self.in_text.search(plain(text)) or (self.anywhere.search(plain(text)) if self.anywhere else None)
        if m:
            return f"nombre en el aviso: {next(g for g in m.groups() if g)}"
        m = self.text.search(text)
        if m:
            return f"texto del aviso: {m.group(0).lower()}"
        return ""

    def polygon(self, r: dict):
        """(name, metric polygon) of the barrio cerrado the listing names, to place a listing without a good pin."""
        if not self.on or not self.polys:
            return None, None
        text = f"{r.get('titulo') or ''} | {r.get('direccion') or ''}"
        for rx, field in ((self.in_field, r.get("barrio") or ""), (self.in_text, text)):
            m = rx.search(plain(field))
            if m:
                found = next(x for x in m.groups() if x)
                for name, g in self.polys:
                    if short(name) == found:
                        return name, g
        return None, None

    def enabled_text(self, r: dict) -> str:
        """The words that say the lot is enabled for more than one house ('' if none)."""
        if not self.on:
            return ""
        m = self.enabled.search(r.get("titulo") or "") or self.enabled_desc.search(r.get("descripcion") or "")
        return m.group(0).lower() if m else ""
