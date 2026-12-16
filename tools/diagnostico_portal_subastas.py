"""Diagnóstico del portal de subastas electrónicas de la Suprema Corte (subastas.scba.gov.ar).

El portal no se puede leer desde el servidor donde se armó el lector, así que este script baja unas pocas páginas
desde tu PC y las guarda tal cual, para armar el lector con la estructura real.

Usage:
    python tools/diagnostico_portal_subastas.py

Baja, con una pausa entre consultas: la portada, las páginas de listado o búsqueda que la portada enlace (como mucho
`paginas_max_diagnostico`) y las fichas de `detalle_conocido`. No inicia sesión ni completa formularios.
Output: runs/diagnostico portal/ con cada respuesta (.html/.json/.pdf), un .txt con su texto y "resumen.txt" con los
enlaces, formularios y direcciones de datos que encontró. Ese resumen es lo que hay que mandar.
"""

import json
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src import remates  # noqa: E402
from src.config import load_config  # noqa: E402

LISTING_HINT = re.compile(r"auction|subasta|search|busc|list|filtr|departament|inmueble|categor", re.I)
SKIP_HINT = re.compile(r"login|logout|account|register|registr|password|ingres|signin|cuenta|\.(?:jpe?g|png|gif|css|ico)$",
                       re.I)
DATA_URL = re.compile(r"""["'](/[^"'\s]*(?:api|Api|json|Json|Get|get|Search|search|List|list|Ajax|ajax)[^"'\s]*)["']""")


class _Page(HTMLParser):
    """Links, forms (with their fields and options) and scripts of one page."""

    def __init__(self):
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.forms: list[dict] = []
        self.scripts: list[str] = []
        self._a: str | None = None
        self._a_text: list[str] = []
        self._select: dict | None = None
        self._option: bool = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self._a, self._a_text = a["href"], []
        elif tag == "form":
            self.forms.append({"action": a.get("action", ""), "method": a.get("method", "get"), "campos": []})
        elif tag in ("input", "textarea") and self.forms:
            self.forms[-1]["campos"].append({"tag": tag, "name": a.get("name"), "type": a.get("type"),
                                             "value": (a.get("value") or "")[:60]})
        elif tag == "select":
            self._select = {"tag": "select", "name": a.get("name") or a.get("id"), "opciones": []}
            if not self.forms:
                self.forms.append({"action": "(fuera de un form)", "method": "", "campos": []})
            self.forms[-1]["campos"].append(self._select)
        elif tag == "option" and self._select is not None:
            self._select["opciones"].append(a.get("value", ""))
            self._option = True
        elif tag == "script" and a.get("src"):
            self.scripts.append(a["src"])

    def handle_endtag(self, tag):
        if tag == "a" and self._a is not None:
            self.links.append((self._a, " ".join("".join(self._a_text).split())[:60]))
            self._a = None
        elif tag == "select":
            self._select = None
        elif tag == "option":
            self._option = False

    def handle_data(self, data):
        if self._a is not None:
            self._a_text.append(data)
        if self._option and self._select is not None and data.strip():
            v = self._select["opciones"][-1]
            if "=" not in v:
                self._select["opciones"][-1] = f"{v}={data.strip()[:40]}"


def _slug(url: str) -> str:
    u = urlparse(url)
    s = (u.path.strip("/") or "portada") + (f" {u.query}" if u.query else "")
    return re.sub(r"[^\w.-]+", " ", s).strip()[:90] or "portada"


def main() -> None:
    import requests
    c = load_config(None)["remates"]["portal"]
    base = c["url_base"].rstrip("/")
    host = urlparse(base).netloc
    out = ROOT / "runs" / "diagnostico portal"
    out.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers.update({"User-Agent": "scouting-zanara (lector de subastas, uso interno)",
                      "Accept-Language": "es-AR,es;q=0.9"})
    lines: list[str] = []
    done: set[str] = set()

    def get(url: str):
        if done:
            time.sleep(c.get("pausa_s", 3))
        done.add(url)
        try:
            r = s.get(url, timeout=c.get("timeout_s", 60))
        except Exception as e:                               # noqa: BLE001 - goes to the summary
            lines.append(f"\n=== {url}\nFALLA: {type(e).__name__}: {e}")
            print(f"FALLA {url}: {type(e).__name__}")
            return None
        ctype = r.headers.get("content-type", "")
        ext = "pdf" if "pdf" in ctype else "json" if "json" in ctype else "html"
        name = _slug(r.url)
        (out / f"{name}.{ext}").write_bytes(r.content)
        text = ""
        if ext == "pdf":
            text = remates.pdf_to_text(r.content)
        elif ext == "json":
            text = r.text
        else:
            text = remates.html_to_text(r.text)
        (out / f"{name}.txt").write_text(text, encoding="utf-8")
        hops = " -> ".join(h.headers.get("location", "?") for h in r.history)
        lines.append(f"\n=== {url}\nHTTP {r.status_code} · {ctype} · {len(r.content)} bytes · final: {r.url}"
                     + (f"\nredirecciones: {hops}" if hops else ""))
        lines.append("texto (primeros renglones):")
        lines.extend([f"  {ln[:120]}" for ln in [x for x in text.splitlines() if x.strip()][:25]])
        print(f"HTTP {r.status_code} {r.url} ({len(r.content)} bytes) -> {name}.{ext}")
        return r if ext == "html" else None

    def describe(r) -> list[str]:
        p = _Page()
        p.feed(r.text)
        internal = []
        for href, label in p.links:
            u = urljoin(r.url, href)
            if urlparse(u).netloc == host and u not in internal:
                internal.append(u)
                lines.append(f"  enlace: {u}  [{label}]")
        for f in p.forms:
            lines.append(f"  formulario: {f['method'].upper()} {f['action']}")
            for fld in f["campos"]:
                lines.append(f"    campo: {json.dumps(fld, ensure_ascii=False)[:600]}")
        for src in p.scripts:
            lines.append(f"  script: {urljoin(r.url, src)}")
        for m in sorted(set(DATA_URL.findall(r.text))):
            lines.append(f"  posible dirección de datos: {m}")
        return internal

    r = get(base + "/")
    candidates: list[str] = []
    if r is not None:
        candidates = [u for u in describe(r) if LISTING_HINT.search(u) and not SKIP_HINT.search(u)]
    for u in candidates[: c.get("paginas_max_diagnostico", 8)]:
        if u in done or re.search(r"AutoAuctionData/\d+", u):
            continue
        r2 = get(u)
        if r2 is not None:
            describe(r2)
    for aid in c.get("detalle_conocido", []):
        u = f"{base}/Auctions/AutoAuctionData/{aid}"
        if u in done:
            continue
        r3 = get(u)
        if r3 is not None:
            describe(r3)
    (out / "resumen.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"\n{len(done)} consultas. Todo quedó en: {out}")
    print('Mandame el archivo "resumen.txt" de esa carpeta (y, si podés, la carpeta entera comprimida).')


if __name__ == "__main__":
    main()
