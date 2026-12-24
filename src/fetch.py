"""Own scraper: download the portals' search-result pages and keep the raw listings.

Zonaprop: each results page embeds ~30 listings as JSON (price, surface, address, lat/lon); no detail pages.
Mercado Libre: results pages give price and address only; total surface and lat/lon come from the detail
page, which is fetched once per listing and cached (data/cache_mercadolibre.json), so a normal week only
opens the new listings.
Traffic is kept low: one weekly run, sequential requests, a pause between requests.
"""

import json
import random
import re
import time
from datetime import date
from pathlib import Path

import requests

from .config import path

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9",
}
BLOCK_MARKERS = ("Just a moment", "cf-chl", "Attention Required", "captcha-delivery", "awswaf",
                 "challenge-container", "account-verification")


class PortalHealth:
    """What went wrong while scraping a portal; anything here is reported as a failure, not as 'no news'."""

    def __init__(self, portal: str):
        self.portal = portal
        self.pages_ok = 0
        self.errors: list[str] = []
        self.listings = 0
        self.warnings: list[str] = []      # minor issues: shown in resumen.txt, never a failure

    @property
    def failed(self) -> bool:
        return bool(self.errors) or self.listings == 0

    def as_dict(self) -> dict:
        return {"portal": self.portal, "paginas_ok": self.pages_ok, "avisos": self.listings,
                "errores": self.errors, "avisos_menores": self.warnings, "falla": self.failed}


class BlockedError(RuntimeError):
    """The portal answered with a 403/429 or an anti-bot challenge: don't insist, try again later."""


def _get(session: requests.Session, url: str, cfg: dict) -> str:
    """GET with retries. A 403/429 means the portal is rate-limiting us: wait long, then try again."""
    last, blocks = "", 0
    max_blocks = cfg.get("reintentos_bloqueo", cfg["reintentos"])
    for attempt in range(cfg["reintentos"] + 1):
        blocked = False
        try:
            r = session.get(url, headers=HEADERS, timeout=45)
            blocked = r.status_code in (403, 429) or any(m in r.text[:5000] for m in BLOCK_MARKERS)
            if r.status_code == 200 and not blocked:
                return r.text
            last = f"HTTP {r.status_code}" + (" (bloqueo)" if blocked else "")
        except requests.RequestException as e:
            last = type(e).__name__
        if blocked:
            blocks += 1
            if blocks > max_blocks:          # insisting is what makes the portal harden the block
                raise BlockedError(f"{url}: {last}")
        if attempt < cfg["reintentos"]:
            wait = cfg["espera_bloqueo_s"] if blocked else cfg["pausa_reintento_s"] * (attempt + 1)
            print(f"    {last} en {url.rsplit('/', 1)[-1]}; espero {wait}s y reintento")
            time.sleep(wait)
    raise (BlockedError if blocks else RuntimeError)(f"{url}: {last}")


def _zonaprop_page(html: str) -> tuple[list[dict], dict]:
    key = '"listPostings":'
    i = html.find(key)
    if i < 0:
        raise ValueError("no se encontró listPostings (¿cambió el formato de la página?)")
    decoder = json.JSONDecoder()
    postings = decoder.raw_decode(html[i + len(key):])[0]
    j = html.find('"paging":')
    paging = decoder.raw_decode(html[j + len('"paging":'):])[0] if j >= 0 else {}
    return postings, paging


def _page_url(url: str, n: int) -> str:
    return url if n == 1 else re.sub(r"\.html$", f"-pagina-{n}.html", url)


def _usd_price(post: dict) -> float | None:
    for op in post.get("priceOperationTypes") or []:
        for pr in op.get("prices") or []:
            if (pr.get("currency") or "").upper() == "USD" and pr.get("amount"):
                return float(pr["amount"])
    return None


class _Crawler:
    def __init__(self, cfg: dict, health: PortalHealth):
        self.cfg, self.health, self.session = cfg, health, requests.Session()

    def html(self, url: str) -> str:
        time.sleep(self.cfg["pausa_entre_paginas_s"] + random.uniform(0, self.cfg["pausa_entre_paginas_s"]))
        text = _get(self.session, url, self.cfg)
        self.health.pages_ok += 1
        return text

    def page(self, url: str) -> tuple[list[dict], dict]:
        """A Zonaprop results page: (postings, paging)."""
        return _zonaprop_page(self.html(url))

    def status(self, url: str, pid: str) -> str:
        """Whether a Zonaprop listing is still published (its detail page counts as one page of the budget)."""
        time.sleep(self.cfg["pausa_entre_paginas_s"] + random.uniform(0, self.cfg["pausa_entre_paginas_s"]))
        out = _posting_status(self.session, url, pid)
        self.health.pages_ok += 1
        return out

    def pages(self, url: str, first: tuple[list[dict], dict] | None = None) -> tuple[list[dict], dict]:
        """All pages of one search (only valid when it has <= max_paginas_por_busqueda pages)."""
        postings, paging = first or self.page(url)
        out = list(postings)
        for n in range(2, int(paging.get("totalPages") or 1) + 1):
            out.extend(self.page(_page_url(url, n))[0])
        return out, paging


# Zonaprop's page for a finished listing (Gonzalo, 01/12/2026): "Este aviso ya no está publicado / Fue finalizado
# por el anunciante", at the same URL
GONE = re.compile(r"ya no est(?:á|a|&aacute;|\\u00e1) publicad[oa]|fue finalizado por|aviso finalizado", re.I)


def _posting_status(session: requests.Session, url: str, pid: str) -> str:
    """'publicado' | 'finalizado' | 'desconocido' for one detail page; one request, no retries. A block raises
    BlockedError. Only a page that clearly says so (or a 404/410, or a redirect away from the listing) is
    'finalizado': anything unclear is 'desconocido' and the listing stays."""
    try:
        r = session.get(url, headers=HEADERS, timeout=45)
    except requests.RequestException:
        return "desconocido"
    text = r.text or ""
    if r.status_code in (403, 429) or any(m in text[:5000] for m in BLOCK_MARKERS):
        raise BlockedError(f"{url}: HTTP {r.status_code} (bloqueo)")
    if r.status_code in (404, 410) or GONE.search(text):
        return "finalizado"
    if r.status_code == 200 and getattr(r, "history", None) and pid not in (getattr(r, "url", "") or ""):
        return "finalizado"                       # sent to a search page: the listing is gone
    if r.status_code == 200 and pid in text:
        return "publicado"
    return "desconocido"

def _search(crawler: _Crawler, url: str, max_pages: int) -> tuple[list[dict], int]:
    """Zonaprop challenges page >= 10 of any search, so each request list can only reach ~270 listings.
    Bigger searches are walked in price slices: sorted by price ascending, then 'price >= last price seen'."""
    first = crawler.page(url)
    total, total_pages = first[1].get("total", "?"), int(first[1].get("totalPages") or 1)
    print(f"  {url.rsplit('/', 1)[-1]}: {total} avisos en {total_pages} páginas")
    if total_pages <= max_pages:
        return crawler.pages(url, first)[0], int(first[1].get("total") or 0)
    items, floor, slice_no = [], None, 0
    base = url[:-len(".html")]
    while True:
        slice_no += 1
        s_url = base + (f"-mas-{int(floor)}-dolar" if floor else "") + "-orden-precio-ascendente.html"
        s_first = crawler.page(s_url)
        s_pages = int(s_first[1].get("totalPages") or 1)
        if s_pages <= max_pages:
            items.extend(crawler.pages(s_url, s_first)[0])
            print(f"    tramo {slice_no}: desde USD {floor or 0:,.0f}, {s_first[1].get('total')} avisos (último)")
            return items, int(first[1].get("total") or 0)
        chunk = list(s_first[0])
        for n in range(2, max_pages + 1):
            chunk.extend(crawler.page(_page_url(s_url, n))[0])
        items.extend(chunk)
        prices = [p for p in (_usd_price(c) for c in chunk) if p]
        new_floor = max(prices) if prices else None
        print(f"    tramo {slice_no}: desde USD {floor or 0:,.0f}, siguiente desde USD {new_floor or 0:,.0f}")
        if new_floor is None or (floor is not None and new_floor <= floor):
            raise ValueError(f"{url}: no se pudo avanzar por tramos de precio (tope USD {floor})")
        floor = new_floor


def fetch_zonaprop(cfg: dict, run_dir: Path) -> tuple[list[dict], PortalHealth]:
    if (cfg.get("incremental") or {}).get("activo"):          # municipios too big for one run (CABA)
        return fetch_zonaprop_incremental(cfg, run_dir)
    p, prod = cfg["portales"]["zonaprop"], cfg["productos"]
    health = PortalHealth("zonaprop")
    crawler = _Crawler(p, health)
    items: list[dict] = []
    urls = list(p["start_urls"])
    if prod["activo"]:           # small lots (comparables for loteo), after the main searches
        urls += prod["comparables"].get("busquedas_zonaprop") or []

    def run_search(url: str) -> None:
        found, expected = _search(crawler, url, p["max_paginas_por_busqueda"])
        # The portal's total counts repeated postings (featured ones show up on more than one page), so the
        # coverage check uses the rows received; repeated postings are only a minor note.
        rows, unique = len(found), len({f.get("postingId") for f in found})
        if rows < p["cobertura_minima"] * expected:
            health.errors.append(f"{url}: se bajaron {rows} de {expected} avisos")
        elif unique < rows:
            health.warnings.append(f"{url}: {rows} avisos, {rows - unique} repetidos por el portal")
        for post in found:
            post["_search_url"] = url
        items.extend(found)

    deferred = []
    for url in urls:
        try:
            run_search(url)
        except BlockedError as e:
            print(f"    bloqueo en {url.rsplit('/', 1)[-1]}: se reintenta al final de la corrida")
            deferred.append((url, str(e)))
        except (RuntimeError, ValueError) as e:
            health.errors.append(str(e))
    if deferred:                 # on 19/10/2026 the block lifted ~40 min after the first 403
        wait = p.get("espera_recupero_s", 1500)
        print(f"  {len(deferred)} búsqueda(s) bloqueada(s): espero {wait}s y las reintento una vez")
        time.sleep(wait)
        for url, first_error in deferred:
            try:
                run_search(url)
                health.warnings.append(f"{url}: bloqueada al principio, recuperada al final ({first_error})")
            except (RuntimeError, ValueError) as e:
                health.errors.append(f"{e} (también falló el reintento al final de la corrida)")
    health.listings = len({i.get("postingId") for i in items})
    raw_path = run_dir / "raw_zonaprop.json"
    raw_path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    print(f"zonaprop: {len(items)} avisos en {health.pages_ok} páginas, {len(health.errors)} errores -> {raw_path}")
    return items, health


def load_raw(run_dir: Path, portal: str) -> list[dict]:
    """Reuse a previous download (python -m src.main --reusar runs/<fecha>)."""
    return json.loads((run_dir / f"raw_{portal}.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- Mercado Libre

def _ml_url(meta: dict) -> str:
    """Listing URL from a results card. Sponsored cards carry an ad-click tracking URL (click1.../brand_ads/...)
    that may already include the scheme: never open it (it would count as an ad click); use the item's
    canonical URL instead, which Mercado Libre redirects to the listing."""
    url = re.sub(r"^(https?://)+", "", meta.get("url") or "")
    if not url or "click" in url.split("/", 1)[0] or "brand_ads" in url:
        m = re.match(r"([A-Z]{3})-?(\d+)$", meta.get("id") or "")
        return f"https://articulo.mercadolibre.com.ar/{m.group(1)}-{m.group(2)}" if m else ""
    return "https://" + url


def _ml_cards(html: str) -> tuple[list[dict], str | None, int]:
    """Listings of one Mercado Libre results page, the next page URL and the total announced."""
    decoder = json.JSONDecoder()
    cards, seen = [], set()
    for m in re.finditer(r'"polycard":\{"unique_id"', html):
        pc = decoder.raw_decode(html[m.start() + len('"polycard":'):])[0]
        meta = pc.get("metadata") or {}
        if meta.get("id") in seen:
            continue
        seen.add(meta.get("id"))
        comp = {c.get("type"): c.get(c.get("type")) or {} for c in pc.get("components") or []}
        price = (comp.get("price") or {}).get("current_price") or {}
        cards.append({
            "id": meta.get("id"),
            "url": _ml_url(meta),
            "titulo": (comp.get("title") or {}).get("text", ""),
            "headline": (comp.get("headline") or {}).get("text", ""),
            "precio": price.get("value"),
            "moneda": price.get("currency"),
            "atributos_card": (comp.get("attributes_list") or {}).get("texts") or [],
            "ubicacion": (comp.get("location") or {}).get("text", ""),
        })
    nxt = re.search(r'"next_page":\{"value":"[^"]*","url":"([^"]+)","show":true', html)
    total = re.search(r'"results_limit":(\d+)', html)
    if not cards and '"results"' not in html:
        raise ValueError("no se encontraron avisos (¿cambió el formato de la página?)")
    next_url = json.loads('"' + nxt.group(1) + '"') if nxt else None      # the URL comes JSON-escaped
    return cards, next_url, int(total.group(1)) if total else 0


def _ml_description(html: str) -> str:
    """Listing text (where the lot's front and depth usually are), cut to keep the cache small."""
    m = re.search(r'"description":(?=\{"component_id":"description")', html)
    if not m:
        return ""
    try:
        return (json.JSONDecoder().raw_decode(html[m.end():])[0].get("content") or "")[:3000]
    except ValueError:
        return ""


def _ml_detail(html: str) -> dict:
    attrs = dict(re.findall(r'\{"id":"([^"]+)","text":"([^"]+)"\}', html))
    loc = re.search(r'"location":\{"latitude":"?(-?[\d.]+)"?,"longitude":"?(-?[\d.]+)', html)
    addr = re.search(r'"item_address":"([^"]*)"', html)
    return {
        "descripcion": _ml_description(html),
        "superficie_total": attrs.get("Superficie total"),
        "superficie_cubierta": attrs.get("Superficie cubierta"),
        "superficie_terreno": attrs.get("Superficie de terreno") or attrs.get("Superficie del terreno"),
        "tipo_inmueble": attrs.get("Tipo de inmueble") or attrs.get("Tipo de casa") or "",
        "lat": float(loc.group(1)) if loc else None,
        "lon": float(loc.group(2)) if loc else None,
        "direccion": addr.group(1) if addr else "",
        "detalle_bajado": time.strftime("%Y-%m-%d"),
    }


def _ml_detail_empty(d: dict) -> bool:
    """A detail page with nothing in it: no pin, no surface, no description, no type, no address."""
    return not any(d.get(k) for k in ("lat", "superficie_total", "superficie_cubierta", "superficie_terreno",
                                       "descripcion", "tipo_inmueble", "direccion"))


def _ml_keep_page(run_dir: Path, name: str, url: str, html: str, keep: int = 3) -> None:
    """Keep the first pages Mercado Libre answered instead of what was expected, to see what they are."""
    n = len(list(run_dir.glob(f"{name}_*.html"))) + 1
    if n <= keep:
        (run_dir / f"{name}_{n}.html").write_text(f"<!-- {url} -->\n{html}", encoding="utf-8")


def _card_total(card: dict) -> float | None:
    for t in card["atributos_card"]:
        m = re.match(r"([\d.,]+)\s*m²\s*totales", t)
        if m:
            return float(m.group(1).replace(".", "").replace(",", "."))
    return None


def _ml_sweep_due(saved: dict | None, days: int) -> bool:
    """Whether a search has to be downloaded again (calendar days, so a run a few minutes earlier than last
    week's still counts as a week)."""
    return not saved or not days or (date.today() - date.fromisoformat(saved["fecha"])).days >= days


def _ml_cheapest_first(cards: list[dict], usd: float) -> list[dict]:
    """Cards by USD per m² of land, so a small batch opens the likeliest hits first. Without surface or price on
    the card: in the middle. Pesos only need a rough rate here, it's just the order."""
    def per_m2(card):
        total, price = _card_total(card), card.get("precio")
        if not total or not price:
            return None
        return price / (usd if card.get("moneda") == "ARS" else 1) / total
    known = sorted(v for v in map(per_m2, cards) if v is not None)
    middle = known[len(known) // 2] if known else 0
    return sorted(cards, key=lambda c: middle if per_m2(c) is None else per_m2(c))


def fetch_mercadolibre(cfg: dict, run_dir: Path, cache_path: Path) -> tuple[list[dict], PortalHealth]:
    p = cfg["portales"]["mercadolibre"]
    z, c, prod = cfg["zonificacion"], cfg["criterio"], cfg["productos"]
    health = PortalHealth("mercadolibre")
    crawler = _Crawler(p, health)
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    items: dict[str, dict] = {}
    searches = list(p["busquedas"])
    if prod["activo"]:           # small lots: comparables for loteo (the card is enough, no detail page)
        searches += [{"url": u, "tipologia": "terreno"} for u in prod["comparables"]["busquedas_mercadolibre"]]
    # Municipios with a big sweep (Tigre: ~94 pages, about what Mercado Libre takes before asking for a captcha):
    # each search is downloaded every barrido_dias and its listings are kept for the runs in between.
    sweep_days = p.get("barrido_dias", 0)
    store_path = path(p["cache_barrido"]) if sweep_days else None
    store = json.loads(store_path.read_text(encoding="utf-8")) if sweep_days and store_path.exists() else {}
    from_store: list[str] = []           # dates of the saved lists used in this run

    def use_saved(search: dict) -> None:
        saved = store.get(search["url"])
        if saved:
            from_store.append(saved["fecha"])
            for card in saved["avisos"]:
                items.setdefault(card["id"], dict(card))

    soft_blocked = False
    for search in searches:
        url, expected, got = search["url"], 0, 0
        found: list[dict] = []
        if soft_blocked or not _ml_sweep_due(store.get(url), sweep_days):
            use_saved(search)
            continue
        try:
            while url:
                html = crawler.html(url)
                try:
                    cards, next_url, total = _ml_cards(html)
                except ValueError:
                    # From 08/12/2026 Mercado Libre answers with HTTP 200 and no listings after a heavy sweep
                    # (Tigre, CABA), for hours: a soft block. Keep the page and stop asking for this run.
                    _ml_keep_page(run_dir, "ml_sin_avisos", url, html)
                    raise BlockedError("Mercado Libre devolvió una página sin avisos (posible bloqueo)")
                url = next_url
                expected = expected or total
                for card in cards:
                    card["tipologia_busqueda"] = search["tipologia"]
                    items.setdefault(card["id"], card)
                found += cards
                got += len(cards)
        except BlockedError as e:
            health.errors.append(f"{search['url']}: {e}; no se piden más páginas ni fichas en esta corrida")
            soft_blocked = True
            use_saved(search)
            continue
        except (RuntimeError, ValueError) as e:
            health.errors.append(f"{search['url']}: {e}")
            use_saved(search)
            continue
        print(f"  {search['url'].split('.ar/', 1)[-1]}: {got} de {expected} avisos")
        if got < p["cobertura_minima"] * expected:
            health.errors.append(f"{search['url']}: se bajaron {got} de {expected} avisos")
            use_saved(search)
        elif sweep_days:
            store[search["url"]] = {"fecha": date.today().isoformat(), "avisos": found}
            store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
    if from_store:
        health.warnings.append(f"{len(from_store)} búsqueda(s) con la lista guardada (barrido cada {sweep_days} días; "
                               f"la más vieja, del {date.fromisoformat(min(from_store)):%d/%m})")

    # detail pages: only listings not cached yet that could still be a hit
    todo = []
    for card in items.values():
        if card["id"] in cache:
            continue
        total = _card_total(card)
        price = card["precio"] or 0
        big = prod["activo"] and total is not None and total >= prod["sup_min_gran_predio"]   # reported at any price
        if total is not None and (total < z["superficie_min_prefiltro"]
                                  or (price >= c["incidencia_casi_max_usd"] * total * z["fot_max"] and not big)):
            continue                      # can't be a hit even with the best zone: no need for the detail
        todo.append(card)
    if sweep_days:
        todo = _ml_cheapest_first(todo, p["orden_fichas_usd"])
    limit = p["max_detalles_por_corrida"]
    if p.get("max_paginas_con_fichas"):  # what the searches already used comes out of the detail pages
        limit = max(0, min(limit, p["max_paginas_con_fichas"] - health.pages_ok))
    if soft_blocked:
        limit = 0
    if len(todo) > limit:                # the rest waits for the next run (src/agenda.py reads this)
        health.warnings.append(f"fichas pendientes: {len(todo) - limit} quedan para la próxima corrida")
    todo = todo[:limit]
    print(f"  mercadolibre: {len(todo)} fichas nuevas para abrir ({len(cache)} ya en caché)")
    ficha_errors = 0
    empty: list[tuple[str, dict]] = []   # empty detail pages in a row, cached only once a good one follows
    for i, card in enumerate(todo, 1):
        try:
            html = crawler.html(card["url"])
            detail = _ml_detail(html)
            if _ml_detail_empty(detail):
                # a soft block also serves empty detail pages (1.741 were cached that way, 08-20/12/2026,
                # and never reopened): several in a row = blocked, nothing of them is cached
                _ml_keep_page(run_dir, "ml_ficha_vacia", card["url"], html)
                empty.append((card["id"], detail))
                if len(empty) >= p.get("fichas_vacias_bloqueo", 3):
                    raise BlockedError(f"{len(empty)} fichas seguidas sin datos (posible bloqueo)")
                continue
            for cid, d in empty:             # isolated empty pages (e.g. a listing just taken down)
                cache[cid] = d
            empty = []
            cache[card["id"]] = detail
        except BlockedError as e:            # blocked: stop opening detail pages, it is a real failure
            health.errors.append(f"bloqueo abriendo fichas: {e}; las que faltan quedan para la próxima corrida")
            break
        except (RuntimeError, ValueError) as e:
            # one listing that doesn't open is not a failure of the portal (it's retried next week)
            ficha_errors += 1
            health.warnings.append(f"ficha {card['id']}: {str(e)[:200]}")
            if ficha_errors > p.get("errores_fichas_max", 10):
                health.errors.append(f"{ficha_errors} fichas con error: se corta")
                break
        if i % 50 == 0:
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            print(f"    {i}/{len(todo)} fichas")
    cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    out = [{**card, "detalle": cache.get(card["id"])} for card in items.values()]
    health.listings = len(out)
    (run_dir / "raw_mercadolibre.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"mercadolibre: {len(out)} avisos, {health.pages_ok} páginas, {len(health.errors)} errores")
    return out, health


# ---------------------------------------------------------------- Zonaprop, incremental download (Fase C)
#
# For municipios too big for one run (CABA: ~250 pages vs. the ~60 Zonaprop tolerates). Decided by Gonzalo on
# 16/11/2026. The listings live in a stock on disk (incremental.estado); each run spends at most
# incremental.paginas_por_corrida pages:
#   1. news: for every search already walked once, its newest-first pages until a page brings nothing new
#      (at most novedades_max_paginas);
#   2. sweep: with the rest of the budget, the price-slice walk continues where the last run stopped. When a
#      search is walked to the end the cycle closes: its listings not seen during the cycle are dropped (sold or
#      removed) and the next sweep starts again from the cheapest. The first sweep is the seed.
# Every run evaluates the whole stock, as if it had downloaded everything; the novelty logic downstream (Sheet,
# mail) doesn't change. A block stops the run's crawl (progress is kept) and is reported as a failure.

import gzip as _gzip
from datetime import date as _date


def _state_path(cfg: dict) -> Path:
    from .config import path
    slug = cfg["municipio"]["slug"]
    return path(cfg["incremental"]["estado"].format(sufijo="" if slug == "san_isidro" else f"_{slug}"))


def load_state(file: Path) -> dict:
    if not file.exists():
        return {"stock": {}, "busquedas": {}}
    return json.loads(_gzip.decompress(file.read_bytes()))


def save_state(file: Path, state: dict) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".tmp")
    tmp.write_bytes(_gzip.compress(json.dumps(state, ensure_ascii=False).encode("utf-8")))
    tmp.replace(file)


def _slice(crawler: _Crawler, url: str, floor: float | None, max_pages: int) -> tuple[list[dict], float | None, int]:
    """One price slice of a search from `floor` (None = the cheapest): (postings, next floor or None if it was the
    last slice, total announced by that slice's first page)."""
    s_url = url[:-len(".html")] + (f"-mas-{int(floor)}-dolar" if floor else "") + "-orden-precio-ascendente.html"
    first = crawler.page(s_url)
    total = int(first[1].get("total") or 0)
    if int(first[1].get("totalPages") or 1) <= max_pages:
        return crawler.pages(s_url, first)[0], None, total
    chunk = list(first[0])
    for n in range(2, max_pages + 1):
        chunk.extend(crawler.page(_page_url(s_url, n))[0])
    prices = [p for p in (_usd_price(c) for c in chunk) if p]
    new_floor = max(prices) if prices else None
    if new_floor is None or (floor is not None and new_floor <= floor):
        raise ValueError(f"{url}: no se pudo avanzar por tramos de precio (tope USD {floor})")
    return chunk, new_floor, total


_RUN_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{4}$")           # real runs; reprocesses have a suffix
_ZP_ID = re.compile(r"zonaprop\.com\.ar/\S*?-(\d+)\.html")


def hits_to_recheck(run_dir: Path, stock: dict, rc: dict, today: str) -> list[str]:
    """postingIds of the last real run's hits (rc['resultados'], in that order of priority) still in the stock and not
    seen nor checked in the last rc['dias_min'] days, the longest unseen first (CABA error #12, Gonzalo 01/12/2026).
    A hit whose row is another portal's publication counts through its Zonaprop link (otros_links)."""
    import csv
    from datetime import timedelta
    prev = sorted(d for d in run_dir.parent.iterdir() if d.is_dir() and d != run_dir and _RUN_DIR.match(d.name)
                  and (d / "resultado.csv").exists()) if run_dir.parent.exists() else []
    if not prev:
        return []
    rank = {res: i for i, res in enumerate(rc.get("resultados") or ["oportunidad", "gran_predio"])}
    found: dict[str, int] = {}
    with open(prev[-1] / "resultado.csv", encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if r.get("resultado") not in rank:
                continue
            ids = [r["id"].split("-", 1)[1]] if (r.get("id") or "").startswith("zonaprop-") else []
            ids += _ZP_ID.findall(f"{r.get('url') or ''} {r.get('otros_links') or ''}")
            for pid in ids:
                if pid in stock:
                    found[pid] = min(found.get(pid, 99), rank[r["resultado"]])
    limit = (_date.fromisoformat(today) - timedelta(days=rc.get("dias_min", 6))).isoformat()

    def last(pid):
        return max(stock[pid].get("visto") or "", stock[pid].get("verificado") or "")
    return sorted((p for p in found if last(p) <= limit), key=lambda p: (found[p], last(p)))


def recheck(crawler: _Crawler, state: dict, pids: list[str], today: str, health: PortalHealth) -> list[str]:
    """Open each hit's detail page: a finished listing leaves the stock (and so the run, the mail and the map); a
    published one gets verificado = today. Returns the ids dropped. A block stops it (BlockedError goes up)."""
    stock, gone, unknown = state["stock"], [], 0
    for pid in pids:
        item = stock[pid]["item"]
        if not item.get("url"):
            continue
        st = crawler.status("https://www.zonaprop.com.ar" + item["url"], pid)
        if st == "finalizado":
            gone.append(pid)
            state.setdefault("bajas_rechequeo", []).append(
                {"id": pid, "fecha": today, "titulo": item.get("title") or "", "url": item["url"]})
            del stock[pid]
        elif st == "publicado":
            stock[pid]["verificado"] = today
        else:
            unknown += 1
    print(f"  rechequeo de hits: {len(pids)} fichas, {len(gone)} finalizados, {unknown} sin interpretar")
    if pids and unknown == len(pids):
        health.errors.append(f"rechequeo de hits: no se pudo interpretar ninguna de las {len(pids)} fichas "
                             f"(¿cambió el formato de la página?)")
    elif unknown:
        health.warnings.append(f"rechequeo de hits: {unknown} de {len(pids)} fichas sin interpretar")
    if gone:
        health.warnings.append(f"rechequeo de hits: {len(gone)} de {len(pids)} ya no están publicados y salen del "
                               f"mapa: " + ", ".join(gone))
    return gone


def fetch_zonaprop_incremental(cfg: dict, run_dir: Path) -> tuple[list[dict], PortalHealth]:
    p, inc, prod = cfg["portales"]["zonaprop"], cfg["incremental"], cfg["productos"]
    health = PortalHealth("zonaprop")
    crawler = _Crawler(p, health)
    file = _state_path(cfg)
    state = load_state(file)
    stock, searches = state["stock"], state["busquedas"]
    today = _date.today().isoformat()
    budget = inc["paginas_por_corrida"]
    urls = list(p["start_urls"]) + (list(prod["comparables"].get("busquedas_zonaprop") or []) if prod["activo"] else [])
    for url in urls:
        searches.setdefault(url, {"floor": None, "ciclo_inicio": today, "ciclos_completos": 0, "total_portal": None})

    def keep(posts: list[dict], url: str) -> int:
        new = 0
        for post in posts:
            pid = str(post.get("postingId"))
            new += pid not in stock
            stock[pid] = {"item": post, "visto": today, "busqueda": url,
                          "primera_vez": stock.get(pid, {}).get("primera_vez", today)}
        return new

    def left() -> int:
        return budget - health.pages_ok

    try:
        # 1. news of the searches already walked once
        for url in urls:
            st = searches[url]
            if not st["ciclos_completos"]:
                continue
            recent = url[:-len(".html")] + inc["sufijo_recientes"] + ".html"
            new = 0
            for n in range(1, inc["novedades_max_paginas"] + 1):
                if left() < 1:
                    break
                posts = crawler.page(_page_url(recent, n))[0]
                got = keep(posts, url)
                new += got
                if not got:
                    break
            print(f"  novedades {url.rsplit('/', 1)[-1]}: {new} avisos nuevos")
            save_state(file, state)

        # 1b. recheck the last run's hits: a finished listing would otherwise stay until its search is swept again
        # (~6 weekly runs in CABA). CABA error #12, Gonzalo 01/12/2026
        rc = inc.get("rechequeo") or {}
        if rc.get("fichas_por_corrida") and left() > 0:
            todo = hits_to_recheck(run_dir, stock, rc, today)[:min(rc["fichas_por_corrida"], left())]
            if todo:
                recheck(crawler, state, todo, today, health)
                save_state(file, state)

        # 2. sweep, search by search, slice by slice, while a whole slice still fits in the budget
        turn = state.get("turno", 0) % len(urls)
        order = urls[turn:] + urls[:turn]
        for k, url in enumerate(order):
            st = searches[url]
            while left() >= p["max_paginas_por_busqueda"]:
                posts, nxt, total = _slice(crawler, url, st["floor"], p["max_paginas_por_busqueda"])
                if st["floor"] is None:
                    st["total_portal"] = total
                keep(posts, url)
                if nxt is not None:
                    st["floor"] = nxt
                    save_state(file, state)
                    continue
                # the search was walked to the end: close the cycle
                seen = [pid for pid, v in stock.items() if v["busqueda"] == url and v["visto"] >= st["ciclo_inicio"]]
                gone = [pid for pid, v in stock.items() if v["busqueda"] == url and v["visto"] < st["ciclo_inicio"]]
                for pid in gone:
                    del stock[pid]
                expected = st["total_portal"] or 0
                if len(seen) < p["cobertura_minima"] * expected:
                    health.errors.append(f"{url}: el ciclo completo vio {len(seen)} de {expected} avisos")
                print(f"  ciclo completo {url.rsplit('/', 1)[-1]}: {len(seen)} avisos, {len(gone)} dados de baja")
                st.update(floor=None, ciclo_inicio=today, ciclos_completos=st["ciclos_completos"] + 1)
                state["turno"] = (urls.index(url) + 1) % len(urls)
                save_state(file, state)
                break
            else:
                state["turno"] = urls.index(url)
                break
    except BlockedError as e:
        health.errors.append(f"{e} (descarga incremental: se sigue en la próxima corrida)")
    except (RuntimeError, ValueError) as e:
        health.errors.append(str(e))
    save_state(file, state)

    pending = [u for u in urls if not searches[u]["ciclos_completos"]]
    if pending:
        seeded = sum(1 for v in stock.values() if v["busqueda"] in pending)
        health.warnings.append(f"primera descarga en curso: {len(pending)} búsqueda(s) sin terminar, "
                               f"{seeded} avisos bajados de ellas hasta ahora")
    items = [{**v["item"], "_search_url": v["busqueda"]} for v in stock.values()]
    health.listings = len(items)
    raw_path = run_dir / "raw_zonaprop.json"
    raw_path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    print(f"zonaprop (incremental): {len(items)} avisos en stock, {health.pages_ok} páginas, "
          f"{len(health.errors)} errores -> {raw_path}")
    return items, health
