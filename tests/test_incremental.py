"""Fase C: incremental Zonaprop download, against a fake portal (no network)."""

import re
from datetime import date

import pytest

from src import fetch
from src.config import load_config

SEARCH = "https://www.zonaprop.com.ar/terrenos-venta-capital-federal-mas-200-m2.html"
URL_RE = re.compile(r"^(?P<base>.*?)(?:-mas-(?P<floor>\d+)-dolar)?(?P<order>-orden-precio-ascendente|"
                    r"-orden-publicado-descendente)?(?:-pagina-(?P<n>\d+))?\.html$")


class FakePortal:
    """Listings with distinct prices; 30 per page; challenges any page >= 10 like the real one."""

    def __init__(self, n):
        self.listings = [{"id": i, "price": 1000 * (i + 1), "date": i} for i in range(n)]
        self.block_after = None          # raise BlockedError after this many pages
        self.served = 0

    def page(self, crawler, url):
        self.served += 1
        if self.block_after is not None and self.served > self.block_after:
            raise fetch.BlockedError(f"{url}: HTTP 403 (bloqueo)")
        crawler.health.pages_ok += 1
        m = URL_RE.match(url)
        n = int(m["n"] or 1)
        assert n <= 9, "Zonaprop challenges page 10"
        rows = list(self.listings)
        if m["order"] == "-orden-publicado-descendente":
            rows.sort(key=lambda x: -x["date"])
        else:
            rows.sort(key=lambda x: x["price"])
            if m["floor"]:
                rows = [x for x in rows if x["price"] >= int(m["floor"])]
        pages = max(1, -(-len(rows) // 30))
        chunk = rows[(n - 1) * 30:n * 30]
        posts = [{"postingId": str(x["id"]),
                  "priceOperationTypes": [{"prices": [{"currency": "USD", "amount": x["price"]}]}]} for x in chunk]
        return posts, {"total": len(rows), "totalPages": pages}


@pytest.fixture
def setup(monkeypatch, tmp_path):
    cfg = load_config("caba")
    cfg["portales"]["zonaprop"]["start_urls"] = [SEARCH]
    cfg["incremental"]["estado"] = str(tmp_path / "estado{sufijo}.json.gz")
    portal = FakePortal(600)                                   # 20 pages: more than one run of 12 pages
    monkeypatch.setattr(fetch._Crawler, "page", lambda self, url: portal.page(self, url))
    cfg["incremental"]["paginas_por_corrida"] = 12
    return cfg, portal, tmp_path


def _run(cfg, tmp_path):
    items, health = fetch.fetch_zonaprop(cfg, tmp_path)
    return {i["postingId"] for i in items}, health


def test_seed_over_several_runs_then_news_and_removals(setup, monkeypatch):
    cfg, portal, tmp = setup
    ids, h = _run(cfg, tmp)                                    # run 1: one slice of 9 pages (270 listings)
    assert len(ids) == 270 and h.pages_ok == 9 and not h.errors
    assert any("primera descarga en curso" in w for w in h.warnings)
    ids, h = _run(cfg, tmp)                                    # run 2: second slice
    ids, h = _run(cfg, tmp)                                    # run 3: last slice -> cycle closed
    assert len(ids) == 600 and not h.errors and not any("primera descarga" in w for w in h.warnings)

    # a new listing (newest) and one sold
    portal.listings.append({"id": 9999, "price": 777_777, "date": 10_000})
    portal.listings = [x for x in portal.listings if x["id"] != 5]
    ids, h = _run(cfg, tmp)
    assert "9999" in ids                                       # found by the news pages
    assert h.pages_ok <= 12


def test_removed_listing_is_dropped_after_a_full_cycle(setup, monkeypatch):
    cfg, portal, tmp = setup
    days = iter(["2026-11-17", "2026-11-18", "2026-11-19", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"])

    class D(date):
        @classmethod
        def today(cls):
            return date.fromisoformat(current[0])
    current = [next(days)]
    monkeypatch.setattr(fetch, "_date", D)
    for _ in range(3):                                         # seed: 3 runs
        _run(cfg, tmp)
        current[0] = next(days)
    portal.listings = [x for x in portal.listings if x["id"] != 5]
    for _ in range(4):                                         # next sweep (news pages eat part of the budget)
        ids, h = _run(cfg, tmp)
        current[0] = next(days, current[0])
    assert "5" not in ids and len(ids) == 599


def test_block_keeps_progress_and_is_a_failure(setup, monkeypatch):
    cfg, portal, tmp = setup
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    portal.block_after = 4                                    # blocked for good: the retry after waiting fails too
    ids, h = _run(cfg, tmp)
    assert h.failed and "se sigue en la próxima corrida" in h.errors[0]
    assert ids == set()                                       # the slice wasn't finished: nothing kept yet
    portal.block_after, portal.served = None, 0
    ids, h = _run(cfg, tmp)
    assert len(ids) == 270 and not h.errors


def test_block_waits_and_retries_once(setup, monkeypatch):
    """San Fernando 10 and 11/12/2026: a block on the first page used to lose the whole run. Now it waits
    espera_recupero_s and tries once more, going on from the progress saved."""
    cfg, portal, tmp = setup
    cfg["incremental"]["paginas_por_corrida"] = 18
    waits = []

    def lift(s):                                              # the block lifts while the run waits
        waits.append(s)
        portal.block_after = None
    monkeypatch.setattr(fetch.time, "sleep", lift)
    portal.block_after = 4
    ids, h = _run(cfg, tmp)
    assert waits == [cfg["portales"]["zonaprop"].get("espera_recupero_s", 1500)]
    assert len(ids) == 270 and not h.errors and any("recuperado tras esperar" in w for w in h.warnings)


class _Resp:
    def __init__(self, code, text, url="", history=()):
        self.status_code, self.text, self.url, self.history = code, text, url, list(history)


@pytest.mark.parametrize("resp, expected", [
    (_Resp(200, "<h1>Este aviso ya no está publicado</h1><p>Fue finalizado por el anunciante</p>"), "finalizado"),
    (_Resp(410, "gone"), "finalizado"),
    (_Resp(200, "<html>... clasificado ... 60250503 ...</html>", url="https://x/ficha-60250503.html"), "publicado"),
    (_Resp(200, "<html>resultados</html>", url="https://x/galpones.html", history=[1]), "finalizado"),
    (_Resp(500, "error"), "desconocido"),
    (_Resp(200, "<html>otra cosa</html>"), "desconocido"),
])
def test_posting_status(monkeypatch, resp, expected):
    """CABA error #12 (Gonzalo, 01/12/2026): Zonaprop's page for a finished listing; anything unclear keeps it."""
    monkeypatch.setattr(fetch.requests.Session, "get", lambda self, url, **kw: resp)
    assert fetch._posting_status(fetch.requests.Session(), "https://x/ficha-60250503.html", "60250503") == expected


def test_posting_status_block_raises(monkeypatch):
    monkeypatch.setattr(fetch.requests.Session, "get", lambda self, url, **kw: _Resp(403, "Just a moment"))
    with pytest.raises(fetch.BlockedError):
        fetch._posting_status(fetch.requests.Session(), "https://x/a-1.html", "1")


def test_hits_are_rechecked_and_finished_ones_leave_the_stock(setup, monkeypatch):
    """CABA error #12: the last real run's hits are rechecked (opportunities first, the longest unseen first); a
    finished one leaves the stock, a published one is marked verificado; reprocess folders don't count."""
    cfg, portal, tmp = setup
    runs = tmp / "runs"
    run_dir = runs / "2026-12-08_0000"
    for d, rows in {"2026-12-01_0000": [("zonaprop-1", "oportunidad", ""), ("zonaprop-2", "casi", ""),
                                        ("mercadolibre-MLA9", "gran_predio", "https://www.zonaprop.com.ar/x-3.html"),
                                        ("zonaprop-4", "oportunidad", ""), ("zonaprop-5", "oportunidad", "")],
                    "2026-12-01_0000_reproceso": [("zonaprop-6", "oportunidad", "")]}.items():
        (runs / d).mkdir(parents=True)
        (runs / d / "resultado.csv").write_text("id,resultado,url,otros_links\n" + "".join(
            f"{i},{res},,{links}\n" for i, res, links in rows), encoding="utf-8")
    run_dir.mkdir()
    stock = {str(i): {"item": {"postingId": str(i), "url": f"/x-{i}.html", "title": f"aviso {i}"},
                      "visto": v} for i, v in [(1, "2026-11-20"), (2, "2026-11-20"), (3, "2026-11-20"),
                                               (4, "2026-11-25"), (5, "2026-12-05"), (6, "2026-11-20")]}
    rc = {"fichas_por_corrida": 15, "resultados": ["oportunidad", "gran_predio"], "dias_min": 6}
    todo = fetch.hits_to_recheck(run_dir, stock, rc, "2026-12-08")
    assert todo == ["1", "4", "3"]          # 2 is casi, 5 seen 3 days ago, 6 only in a reprocess folder

    answers = {"1": "finalizado", "4": "publicado", "3": "desconocido"}
    monkeypatch.setattr(fetch, "_posting_status", lambda s, url, pid: answers[pid])
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    state, health = {"stock": stock}, fetch.PortalHealth("zonaprop")
    crawler = fetch._Crawler(cfg["portales"]["zonaprop"], health)
    assert fetch.recheck(crawler, state, todo, "2026-12-08", health) == ["1"]
    assert "1" not in stock and stock["4"]["verificado"] == "2026-12-08" and "verificado" not in stock["3"]
    assert state["bajas_rechequeo"][0]["id"] == "1" and health.pages_ok == 3 and not health.errors
    assert fetch.hits_to_recheck(run_dir, stock, rc, "2026-12-08") == ["3"]      # 4 was just checked


def test_san_isidro_stays_on_full_download():
    assert load_config()["incremental"]["activo"] is False
