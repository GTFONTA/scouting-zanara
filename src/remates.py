"""Remates judiciales del Boletín Oficial de la Provincia de Buenos Aires (Gonzalo, 12/12/2026).

The Sección Judicial of the Boletín Oficial carries the edictos of judicial auctions: partida, nomenclatura,
base, deposit, debts and the dates of the electronic auction. This module reads it, keeps the auctions of the
partido configured in `remates.partido` (097 = San Isidro) in a local cache (data/cache_remates.json, never in
git: the repo is public) and hands the map only the ones Gonzalo asked for:
  1. a whole property (lote, casa, comercio, galpón): no unidad funcional, PH, departamento, cochera, parte
     indivisa or nuda propiedad, checked in the edicto text AND in the padrón (the partida has to be a whole
     parcel of the padrón, and the parcel can't have PH subparcelas in ARBA);
  2. m² construibles of the parcel above `remates.m2_construibles_min` (calculadora of src/mapa.py).
Everything else is listed as "revisar" with its reason, never drawn.

Source: boletinoficial.gba.gob.ar/secciones/<id>/ver, one page per section of one edition, ids sequential
across sections. Low, spaced traffic: one request every `pausa_s` seconds, only new ids after the first run.
"""

import hashlib
import html
import json
import re
import time
import unicodedata
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

MONTHS = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
          "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
ABBR = "ene|feb|mar|abr|may|jun|jul|ago|sep|set|oct|nov|dic"
# every edicto of the Boletín ends with its publication range: "sep. 5 v. sep. 8"
END_MARK = re.compile(rf"\b(?:{ABBR})\.?\s*\d{{1,2}}\s*v\.\s*(?:{ABBR})\.?\s*\d{{1,2}}\b", re.I)
DATE = r"(\d{1,2}\s*/\s*\d{1,2}\s*/\s*\d{2,4}|\d{1,2}\s+de\s+[a-z]+\s+(?:de|del)\s+\d{4})"
EDITION_DATE = re.compile(r"la plata\s*>\s*[a-z]+\s+(\d{1,2})\s+de\s+([a-z]+)\s+de\s+(\d{4})")


def fold(s: str) -> str:
    """lower case, no accents, single spaces: what the regexes below run on."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return re.sub(r"\s+", " ", s)


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "td"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(page: str) -> str:
    p = _Text()
    p.feed(page)
    text = html.unescape("".join(p.out))
    return "\n".join(re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in text.splitlines() if ln.strip())


SECTION_HEADER = re.compile(r"seccion\s+([a-z]+)\s*>\s*pagina")


def pdf_to_text(data: bytes) -> str:
    """Text of a PDF (the Boletín serves each section as a PDF at /secciones/<id>/ver), page by page."""
    import io
    from pypdf import PdfReader
    pages = []
    for pg in PdfReader(io.BytesIO(data)).pages:
        try:
            pages.append(pg.extract_text() or "")
        except Exception:                                  # noqa: BLE001 - one bad page doesn't lose the section
            pages.append("")
    return "\n".join(pages)


def response_text(content: bytes, content_type: str) -> str:
    """Text of a Boletín response: PDF (what it serves) or HTML (kept just in case it changes)."""
    if "pdf" in (content_type or "").lower() or content[:5] == b"%PDF-":
        return pdf_to_text(content)
    return html_to_text(content.decode("utf-8", errors="replace"))


def section_info(text: str) -> tuple[str, str | None]:
    """('judicial' | 'oficial' | ..., 'AAAA-MM-DD' or None) from the page header ("SECCIÓN JUDICIAL > página 1",
    "La Plata > lunes 06 de octubre de 2025"), wherever it is on the page (menus may come first)."""
    f = fold(text)
    m = SECTION_HEADER.search(f) or re.search(r"seccion\s+([a-z]+)", f[:3000])
    kind = m.group(1) if m else ""
    d = EDITION_DATE.search(f)
    iso = None
    if d and d.group(2) in MONTHS:
        iso = date(int(d.group(3)), MONTHS[d.group(2)], int(d.group(1))).isoformat()
    return kind, iso


FURNITURE = re.compile(r"^\s*(?:bolet[ií]n oficial de la provincia de buenos aires.*|la plata\s*>.*|"
                       r"secci[oó]n\s+\w+\s*>\s*p[aá]gina\s*\d+.*)$", re.I | re.M)


def strip_page_furniture(text: str) -> str:
    """Drops the running header of every PDF page, which otherwise lands in the middle of an edicto."""
    return FURNITURE.sub("", text)


def split_edictos(text: str) -> list[str]:
    parts, last = [], 0
    for m in END_MARK.finditer(text):
        chunk = text[last:m.end()].strip()
        if chunk:
            parts.append(chunk)
        last = m.end()
    return parts


def parse_date(s: str) -> str | None:
    f = fold(s)
    m = re.match(r"(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{2,4})", f)
    try:
        if m:
            y = int(m.group(3))
            return date(y + 2000 if y < 100 else y, int(m.group(2)), int(m.group(1))).isoformat()
        m = re.match(r"(\d{1,2})\s+de\s+([a-z]+)\s+(?:de|del)\s+(\d{4})", f)
        if m and m.group(2) in MONTHS:
            return date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1))).isoformat()
    except ValueError:
        return None
    return None


def _date_after(f: str, words: str, span: int = 90) -> str | None:
    for m in re.finditer(words, f):
        d = re.search(DATE, f[m.end():m.end() + span])
        if d:
            return parse_date(d.group(1))
    return None


def _first(pattern: str, text: str, flags=re.I, group: int = 1, limit: int = 220) -> str:
    m = re.search(pattern, text, flags)
    return re.sub(r"\s+", " ", m.group(group)).strip()[:limit] if m else ""


PARTIDA_WORD = r"(?:partidas?|pda\.?)\s*(?:inmobiliarias?)?\s*(?:n[°ºo1]?\.?|nros?\.?|numeros?)?\s*[:.]?\s*"
NUM = r"(\d{1,3}(?:\.\d{3})+|\d{3,7})"


def partidas(text: str, partido: str) -> list[str]:
    """Partidas inmobiliarias of the edicto as padrón `pda` (partido 3 digits + number 6 digits, no check digit).
    Formats seen in the Boletín (14/12/2026): 'Partida Inmobiliaria: 032-016309-9', 'Partida 059885 (097)',
    'Pda. Inmobiliaria 26.473 del partido de Chascomús (027)', 'Partida 183.594' (partido named elsewhere).
    A number without its partido is taken as of the partido the edicto names with its code, or as of `partido`
    if the edicto names San Isidro (097)."""
    f = fold(text)
    found = []
    for m in re.finditer(PARTIDA_WORD + r"(\d{2,3})\s*-\s*" + NUM, f):
        found.append(m.group(1).zfill(3) + m.group(2).replace(".", "").zfill(6))
    for m in re.finditer(PARTIDA_WORD + NUM + r"\s*\(\s*(\d{2,3})\s*\)", f):
        found.append(m.group(2).zfill(3) + m.group(1).replace(".", "").zfill(6))
    if not found:
        code = re.search(r"partido\s+de\s+[a-z .']{2,40}?\(\s*(\d{3})\s*\)", f)
        code = code.group(1) if code else (partido if partido == "097" and
                                           re.search(r"partido de san isidro|\(097\)|partido 097", f) else "")
        for m in re.finditer(PARTIDA_WORD + NUM + r"(?!\s*-)", f):
            if code:
                found.append(code + m.group(1).replace(".", "").zfill(6))
    out = []
    for p in found:
        if len(p) == 9 and p not in out:
            out.append(p)
    return out


# Not a whole property. Each one has the reason that goes to the "revisar" list.
NOT_WHOLE = [
    (r"unidad(?:es)? funcional", "unidad funcional"),
    (r"\bu\.\s?f\.?|\buf\s*(?:n[°ºo]|\d)", "unidad funcional"),
    (r"unidad(?:es)? complementaria", "unidad complementaria"),
    (r"sub\s?-?parcela|\bsubp\.", "subparcela"),
    (r"propiedad horizontal|\bp\.\s?h\.|\bph\b", "propiedad horizontal"),
    (r"departamento(?!s?\s+judicial)(?!\s+de\s+\w+\s+judicial)|\bdpto\b|\bdepto\b", "departamento"),
    (r"\bcochera", "cochera"),
    (r"indivis[oa]s?|cuota\s?parte|parte ideal|porcion ideal|fraccion ideal", "parte indivisa"),
    (r"nuda propiedad|usufructo", "nuda propiedad o usufructo"),
    (r"derechos y acciones", "derechos y acciones (no el dominio)"),
]
PCT = re.compile(r"(?<![\d.,])(\d{1,2}(?:[.,]\d+)?)\s*%\s*(?:indiviso|de\s+la\s+(?:parte|propiedad)|del\s+(?:inmueble|bien|dominio|total))")


def whole_unit_problem(text: str) -> str:
    """'' if the edicto reads as the auction of a whole property; otherwise why not."""
    f = fold(text)
    m = PCT.search(f)
    # "el 100% indiviso", "en forma indivisa", "en block": the whole property, not a share
    f = re.sub(r"100\s*%\s*(?:indivis[oa]s?)?|en forma indivisa|en (?:un solo )?bloc?k?", " ", f)
    if m and float(m.group(1).replace(",", ".")) < 100:
        return f"se remata el {m.group(1)}% (parte indivisa)"
    if re.search(r"\b\d\s*/\s*\d{1,2}\s*(?:avas?\s*partes|partes|indivis)", f):
        return "parte indivisa"
    for pat, why in NOT_WHOLE:
        if re.search(pat, f):
            return why
    return ""


def parse_remate(text: str, partido: str) -> dict | None:
    """The fields Gonzalo needs from one edicto, or None if it isn't a real-estate auction of `partido`."""
    f = fold(text)
    if not re.search(r"remat|subast", f):
        return None
    pdas = partidas(text, partido)
    in_partido = [p for p in pdas if p.startswith(partido)]
    names_partido = "partido de san isidro" in f if partido == "097" else False
    if not in_partido and not (names_partido and not pdas):
        return None
    deudas = []
    for who, pat in (("ARBA", r"\barba\b|rentas"), ("Municipio", r"municipalidad|municipio|tasas? municipal"),
                     ("AySA", r"aysa|aguas argentinas|agua corriente")):
        m = re.search(rf"(?:{pat})[^;]{{0,140}}?\$\s?[\d.,]+[^;.]{{0,40}}", f)
        if m:
            deudas.append(f"{who}: " + re.sub(r"\s+", " ", m.group(0)).strip()[:180])
    base = _first(r"base\s*(?:de\s*(?:la\s*)?subasta)?\s*[:de]*\s*((?:u\$s|usd|u\$d|dolares|\$)\s?[\d.,]+(?:\.-)?)", f)
    base = base.rstrip(".-")
    if not base and re.search(r"sin base", f):
        base = "sin base"
    return {
        "partidas": in_partido,
        "partidas_otras": [p for p in pdas if not p.startswith(partido)],
        "juzgado": _first(r"(juzgado.{5,160}?)(?=,?\s*(?:secretar|comunica|a cargo|hace saber|en (?:los )?autos|[.;:]))",
                          text, re.I | re.S),
        "autos": _first(r"autos?\s*(?:caratulados?)?\s*[:\s\"“”']*[\"“”]\s*([^\"“”]{5,200})", text),
        "direccion": _first(r"(?:ubicad[oa]s?\s+en|sito\s+en|sita\s+en|con frente a)\s+(?:la\s+)?(?:calle\s+)?([^;]{3,90}?\d{1,5})", text),
        "nomenclatura": _first(r"(circ(?:unscripcion)?\.?\s*[ivx\d]+[^;]{0,120}?parc(?:ela)?\.?\s*[\w]+)", f),
        "base": base,
        "senia": _first(r"(sena[^.;]{0,60})", f),
        "deposito": _first(r"(deposito\s+(?:en\s+)?garantia[^.;]{0,80})", f),
        "inicio": _date_after(f, r"comenzar[aá]|inicio|inicia|apertura|fecha de comienzo|comienzo"),
        "fin": _date_after(f, r"finalizar[aá]|finaliza|finalizacion|cierre|cerrar[aá]|concluir[aá]|termina"),
        "visitas": _first(r"(visit(?:as|ar)[^.]{0,160})", f),
        "ocupacion": _first(r"((?:des)?ocupad[oa][^.;]{0,120}|libre de ocupantes[^.;]{0,40})", f),
        "deudas": deudas,
        "problema_unidad": whole_unit_problem(text),
        "texto": re.sub(r"\s+", " ", text).strip(),
    }


def key(r: dict) -> str:
    return hashlib.sha1(((" ".join(r["partidas"])) + "|" + (r.get("fin") or "") + "|"
                         + r["texto"][:200]).encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- Boletín Oficial (network)

class Boletin:
    """Reads sections of the Boletín Oficial by id. Only what's new since the last run is requested."""

    def __init__(self, cfg: dict, session=None):
        import requests
        self.c = cfg
        self.s = session or requests.Session()
        self.s.headers.update({"User-Agent": "scouting-zanara (lector de edictos, uso interno)",
                               "Accept-Language": "es-AR,es;q=0.9"})
        self.requests = 0
        self.failures: list[str] = []

    def get(self, sid: int) -> str | None:
        """Text of section `sid`, or None if there is no such section (yet)."""
        if self.requests:
            time.sleep(self.c.get("pausa_s", 3))
        self.requests += 1
        url = self.c["url_seccion"].format(id=sid)
        try:
            r = self.s.get(url, timeout=self.c.get("timeout_s", 60))
        except Exception as e:                               # noqa: BLE001 - noted as a failure
            self.failures.append(f"{url}: {type(e).__name__}")
            return None
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            self.failures.append(f"{url}: HTTP {r.status_code}")
            return None
        try:
            text = response_text(r.content, r.headers.get("content-type", ""))
        except Exception as e:                               # noqa: BLE001 - noted as a failure
            self.failures.append(f"{url}: no se pudo leer el PDF ({type(e).__name__}: {e})")
            return None
        if SECTION_HEADER.search(fold(text)):
            return text
        self.failures.append(f"{url}: la página respondió pero no trae el texto del Boletín "
                             f"({len(r.content)} bytes; ver python tools/remates_boletin.py --diagnostico {sid})")
        return None

    def raw(self, sid: int):
        """The response of section `sid` as is, for --diagnostico."""
        return self.s.get(self.c["url_seccion"].format(id=sid), timeout=self.c.get("timeout_s", 60))

    def exists(self, sid: int) -> bool:
        return any(self.get(sid + k) is not None for k in range(self.c.get("huecos_max", 3)))

    def latest(self, start: int) -> int:
        """Last id with a section, galloping up from `start` (a known id) and narrowing down."""
        lo, step = start, 256
        while step >= 1:
            while self.exists(lo + step):
                lo += step
            step //= 2
        return lo


def load_cache(p: Path) -> dict:
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"ultimo_id": None, "remates": {}, "secciones_judiciales": {}}


def save_cache(p: Path, cache: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def ingest(cache: dict, sid: int, text: str, partido: str) -> tuple[str, str | None, int]:
    """Adds the auctions of one section to the cache. Returns (kind, edition date, auctions found)."""
    kind, iso = section_info(text)
    if kind != "judicial":
        return kind, iso, 0
    edictos = split_edictos(strip_page_furniture(text))
    n = 0
    for e in edictos:
        r = parse_remate(e, partido)
        if not r:
            continue
        r["seccion_id"], r["fecha_boletin"] = sid, iso
        k = key(r)
        if k not in cache["remates"]:
            r["visto"] = date.today().isoformat()
            cache["remates"][k] = r
            n += 1
    cache["secciones_judiciales"][str(sid)] = {"fecha": iso, "edictos": len(edictos), "remates": n}
    return kind, iso, n


def update(cfg: dict, root: Path, log=print, boletin: Boletin | None = None) -> dict:
    """Reads the sections published since the last run (the first time: back `dias_atras` days) and updates
    data/cache_remates.json. Returns {'secciones', 'judiciales', 'remates_nuevos', 'fallas'}."""
    c = cfg["remates"]
    bc = c["boletin"]
    p = root / c["cache"]
    cache = load_cache(p)
    b = boletin or Boletin(bc)
    stats = {"secciones": 0, "judiciales": 0, "remates_nuevos": 0, "fallas": []}

    def read(sid: int):
        text = b.get(sid)
        if text is None:
            return None
        stats["secciones"] += 1
        kind, iso, n = ingest(cache, sid, text, c["partido"])
        if kind == "judicial":
            stats["judiciales"] += 1
            stats["remates_nuevos"] += n
            ne = cache["secciones_judiciales"][str(sid)]["edictos"]
            log(f"  sección {sid}: judicial del {iso}, {ne} edictos, {n} remates nuevos del partido")
        return iso

    # a first run that read nothing (14/12/2026: PDFs read as HTML) doesn't count as a starting point
    if cache.get("ultimo_id") is None or not (cache.get("secciones_leidas") or cache["secciones_judiciales"]):
        top = b.latest(bc["id_conocido"])
        log(f"Boletín: última sección publicada ≈ {top} ({b.requests} consultas para encontrarla)")
        limit = (date.today() - timedelta(days=c.get("dias_atras", 45))).isoformat()
        sid, misses = top, 0
        while sid > 0 and misses < bc.get("fallas_seguidas_max", 8):
            iso = read(sid)
            misses = misses + 1 if iso is None else 0
            if iso and iso < limit:
                break
            sid -= 1
        cache["ultimo_id"] = top if stats["secciones"] else None
    else:
        sid, misses = cache["ultimo_id"] + 1, 0
        while misses < bc.get("fallas_seguidas_max", 8):
            if read(sid) is None:
                misses += 1
            else:
                misses, cache["ultimo_id"] = 0, sid
            sid += 1
    cache["secciones_leidas"] = cache.get("secciones_leidas", 0) + stats["secciones"]
    cache["actualizado"] = datetime.now().isoformat(timespec="minutes")
    save_cache(p, cache)
    stats["fallas"] = list(dict.fromkeys(b.failures))[:5] + \
        ([f"... y {len(b.failures) - 5} más"] if len(b.failures) > 5 else [])
    if stats["secciones"] == 0:
        stats["fallas"].append("no se pudo leer ninguna sección del Boletín Oficial")
    for sid_s, s in cache["secciones_judiciales"].items():
        if s["edictos"] == 0 and int(sid_s) >= (cache["ultimo_id"] or 0) - 50:
            stats["fallas"].append(f"sección judicial {sid_s}: no se pudieron separar los edictos")
    return stats


# ---------------------------------------------------------------- what goes on the map

def for_map(cfg: dict, root: Path, padron, props: list, by_pda: dict, today: date | None = None) -> tuple[list, list]:
    """(items for the map, [(reason, remate)] to review). props[i][2] = m² construibles of parcel i."""
    c = cfg.get("remates") or {}
    p = root / c.get("cache", "data/cache_remates.json")
    if not c.get("activo") or not p.exists():
        return [], []
    today = today or date.today()
    ph = {}
    phf = (cfg.get("englobamiento") or {}).get("ph_archivo")
    if phf and (root / phf).exists():
        ph = json.loads((root / phf).read_text(encoding="utf-8")).get("subparcelas") or {}
    m2_min = c.get("m2_construibles_min", 1000)
    items, review = [], []
    for k, r in load_cache(p)["remates"].items():
        if r.get("fin") and r["fin"] < today.isoformat():
            continue                                       # already closed
        if not r.get("fin") and r.get("fecha_boletin") and \
                r["fecha_boletin"] < (today - timedelta(days=c.get("dias_sin_fecha", 60))).isoformat():
            continue
        if r.get("problema_unidad"):
            review.append((r["problema_unidad"], r))
            continue
        if not r["partidas"]:
            review.append(("el edicto no trae partida", r))
            continue
        idx = sorted({i for pda in r["partidas"] for i in by_pda.get(pda, [])})
        if not idx:
            review.append(("la partida no es una parcela entera del padrón (puede ser una unidad funcional)", r))
            continue
        sub = [ph[padron.parcels[i]["cca"][:42]] for i in idx if padron.parcels[i]["cca"][:42] in ph]
        if sub:
            review.append((f"la parcela tiene PH ({sub[0]} subparcelas en ARBA)", r))
            continue
        m2 = sum(props[i][2] or 0 for i in idx)
        if m2 <= m2_min:
            review.append((f"{round(m2)} m² construibles (mínimo {m2_min})", r))
            continue
        items.append({"k": k, "parc": idx, "m2": round(m2), "sup": sum(props[i][1] for i in idx),
                      "pda": " ".join(r["partidas"]),
                      **{f: r.get(f) for f in ("juzgado", "autos", "direccion", "nomenclatura", "base", "senia",
                                                "deposito", "inicio", "fin", "visitas", "ocupacion", "deudas",
                                                "fecha_boletin", "seccion_id")},
                      "url": c["boletin"]["url_seccion"].format(id=r["seccion_id"]) if r.get("seccion_id") else "",
                      "texto": r["texto"][:c.get("texto_max", 4000)]})
    items.sort(key=lambda it: it.get("fin") or "9999")
    return items, review
