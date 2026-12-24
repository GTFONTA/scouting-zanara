"""Small scraper tests with saved/synthetic pages (no network)."""

import json
from datetime import timedelta

import pytest

from src import fetch

CFG = {"reintentos": 2, "reintentos_bloqueo": 1, "espera_bloqueo_s": 0, "pausa_reintento_s": 0,
       "pausa_entre_paginas_s": 0, "max_paginas_por_busqueda": 9, "cobertura_minima": 0.95, "espera_recupero_s": 0,
       "start_urls": []}


class FakeResponse:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


class FakeSession:
    """Answers each GET with the next response of the list (and records the URLs)."""

    def __init__(self, responses):
        self.responses, self.urls = list(responses), []

    def get(self, url, **kw):
        self.urls.append(url)
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)


# ---------------------------------------------------------------- bloqueos

def test_403_then_403_is_blocked_error():
    s = FakeSession([FakeResponse(403), FakeResponse(403), FakeResponse(200, "ok")])
    with pytest.raises(fetch.BlockedError):
        fetch._get(s, "https://www.zonaprop.com.ar/x.html", CFG)
    assert len(s.urls) == 2                       # one retry only: never insist a third time


def test_403_then_ok_recovers():
    s = FakeSession([FakeResponse(403), FakeResponse(200, "<html>ok</html>")])
    assert fetch._get(s, "https://x/y.html", CFG) == "<html>ok</html>"


def test_challenge_page_counts_as_block():
    s = FakeSession([FakeResponse(200, "<title>Just a moment...</title>")] * 2)
    with pytest.raises(fetch.BlockedError):
        fetch._get(s, "https://x/y.html", CFG)


def test_server_error_is_not_a_block():
    s = FakeSession([FakeResponse(500)] * 3)
    with pytest.raises(RuntimeError) as e:
        fetch._get(s, "https://x/y.html", CFG)
    assert not isinstance(e.value, fetch.BlockedError)


# ---------------------------------------------------------------- Zonaprop

def _zp_page(ids, total, pages):
    posts = [{"postingId": i, "priceOperationTypes": [{"prices": [{"currency": "USD", "amount": 100000 + n}]}]}
             for n, i in enumerate(ids)]
    return f'<script>var x = {{"listPostings":{json.dumps(posts)},"paging":{{"total":{total},"totalPages":{pages}}}}}</script>'


def test_zonaprop_repeated_featured_is_minor_warning(monkeypatch, tmp_path):
    """02/11 and 09/11: the portal repeats 4 featured postings between pages; 54 rows arrive for a total of 54.
    That must be a minor note, not a failure ('50 de 54')."""
    page1 = _zp_page(list(range(1, 31)), 54, 2)
    page2 = _zp_page(list(range(31, 51)) + [1, 2, 3, 4], 54, 2)
    s = FakeSession([FakeResponse(200, page1), FakeResponse(200, page2)])
    monkeypatch.setattr(fetch.requests, "Session", lambda: s)
    cfg = {"portales": {"zonaprop": {**CFG, "start_urls": ["https://www.zonaprop.com.ar/edificios-venta-san-isidro.html"]}},
           "productos": {"activo": False}}
    items, health = fetch.fetch_zonaprop(cfg, tmp_path)
    assert health.errors == []
    assert not health.failed
    assert len(health.warnings) == 1 and "4 repetidos" in health.warnings[0]
    assert health.listings == 50
    assert s.urls[1].endswith("edificios-venta-san-isidro-pagina-2.html")


def test_zonaprop_blocked_search_retried_at_the_end(monkeypatch, tmp_path):
    ok = _zp_page([1, 2, 3], 3, 1)
    s = FakeSession([FakeResponse(403), FakeResponse(403),            # search A blocked (1 retry)
                     FakeResponse(200, ok),                            # search B fine
                     FakeResponse(200, _zp_page([7, 8], 2, 1))])       # A again, at the end: recovered
    monkeypatch.setattr(fetch.requests, "Session", lambda: s)
    urls = ["https://www.zonaprop.com.ar/a.html", "https://www.zonaprop.com.ar/b.html"]
    cfg = {"portales": {"zonaprop": {**CFG, "start_urls": urls}}, "productos": {"activo": False}}
    items, health = fetch.fetch_zonaprop(cfg, tmp_path)
    assert health.errors == []
    assert any("recuperada al final" in w for w in health.warnings)
    assert health.listings == 5
    assert s.urls == [urls[0], urls[0], urls[1], urls[0]]


def test_zonaprop_unparseable_page_is_error():
    with pytest.raises(ValueError):
        fetch._zonaprop_page("<html>sin datos</html>")


# ---------------------------------------------------------------- Mercado Libre

def test_ml_sponsored_card_never_opens_the_ad_url():
    meta = {"id": "MLA2255369417",
            "url": "https://click1.mercadolibre.com.ar/brand_ads/clicks/MLA/count?a=66%2FZW06"}
    assert fetch._ml_url(meta) == "https://articulo.mercadolibre.com.ar/MLA-2255369417"


def test_ml_sponsored_card_with_scheme_twice():
    meta = {"id": "MLA2255369417", "url": "https://https://click1.mercadolibre.com.ar/brand_ads/clicks/MLA/count?a=1"}
    assert fetch._ml_url(meta) == "https://articulo.mercadolibre.com.ar/MLA-2255369417"


def test_ml_normal_card_keeps_its_url():
    meta = {"id": "MLA1878128015", "url": "inmueble.mercadolibre.com.ar/MLA-1878128015-galpon-a-la-venta-en-beccar-_JM"}
    assert fetch._ml_url(meta) == "https://inmueble.mercadolibre.com.ar/MLA-1878128015-galpon-a-la-venta-en-beccar-_JM"


def test_ml_cards_parse_and_dedupe():
    card = {"unique_id": "u", "metadata": {"id": "MLA1", "url": "terreno.mercadolibre.com.ar/MLA-1-x-_JM"},
            "components": [{"type": "title", "title": {"text": "Lote"}},
                           {"type": "price", "price": {"current_price": {"value": 250000, "currency": "USD"}}},
                           {"type": "attributes_list", "attributes_list": {"texts": ["1.200 m² totales"]}}]}
    blob = json.dumps(card)[1:]                    # without the leading '{': the regex anchors on '"polycard":{"unique_id"'
    html = ('"results":[' + '{"polycard":{' + blob + '},' + '{"polycard":{' + blob + '}]'
            + ',"results_limit":42,"next_page":{"value":"2","url":"https:\\/\\/x\\/_Desde_49","show":true}')
    cards, nxt, total = fetch._ml_cards(html)
    assert len(cards) == 1 and cards[0]["precio"] == 250000
    assert fetch._card_total(cards[0]) == 1200
    assert nxt == "https://x/_Desde_49" and total == 42


def test_ml_detail_page():
    html = ('{"id":"Superficie total","text":"1.200 m²"}{"id":"Tipo de inmueble","text":"Terreno"}'
            '"location":{"latitude":"-34.47","longitude":"-58.51"}"item_address":"Rolón 2300"')
    d = fetch._ml_detail(html)
    assert d["superficie_total"] == "1.200 m²" and d["lat"] == -34.47 and d["direccion"] == "Rolón 2300"


# ---------------------------------------------------------------- Mercado Libre: soft block (from 08/12/2026)

def _ml_cfg(searches):
    return {"portales": {"mercadolibre": {"busquedas": [{"url": u, "tipologia": "terreno"} for u in searches],
                                          "cobertura_minima": 0.9, "max_detalles_por_corrida": 50,
                                          "pausa_entre_paginas_s": 0, "reintentos": 0, "fichas_vacias_bloqueo": 3}},
            "zonificacion": {"superficie_min_prefiltro": 400, "fot_max": 3},
            "criterio": {"incidencia_casi_max_usd": 500}, "productos": {"activo": False}}


def _ml_results(ids):
    cards = []
    for i in ids:
        card = {"unique_id": i, "metadata": {"id": i, "url": f"x.mercadolibre.com.ar/{i}"},
                "components": [{"type": "price", "price": {"current_price": {"value": 1, "currency": "USD"}}}]}
        cards.append('{"polycard":{' + json.dumps(card)[1:] + '}')
    return '"results":[' + ",".join(cards) + '],"results_limit":' + str(len(ids))


def test_ml_page_without_listings_stops_mercadolibre_for_the_run(tmp_path, monkeypatch):
    asked = []

    def html(self, url):
        asked.append(url)
        return "<html>nada</html>"
    monkeypatch.setattr(fetch._Crawler, "html", html)
    out, h = fetch.fetch_mercadolibre(_ml_cfg(["https://x/a", "https://x/b"]), tmp_path, tmp_path / "c.json")
    assert asked == ["https://x/a"]                       # the second search is not even asked for
    assert h.failed and "posible bloqueo" in h.errors[0]
    assert (tmp_path / "ml_sin_avisos_1.html").exists()


def test_ml_empty_detail_pages_in_a_row_are_a_block_and_not_cached(tmp_path, monkeypatch):
    def html(self, url):
        if url.startswith("https://x/"):
            return _ml_results(["MLA1", "MLA2", "MLA3", "MLA4", "MLA5"])
        if url.endswith("MLA1"):
            return '"location":{"latitude":"-34.47","longitude":"-58.51"}'
        return "<html>vacía</html>"
    monkeypatch.setattr(fetch._Crawler, "html", html)
    out, h = fetch.fetch_mercadolibre(_ml_cfg(["https://x/a"]), tmp_path, tmp_path / "c.json")
    cache = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))
    assert list(cache) == ["MLA1"]                        # MLA2-4 empty in a row: not cached, MLA5 not opened
    assert any("bloqueo abriendo fichas" in e for e in h.errors)


def test_ml_isolated_empty_detail_page_is_cached(tmp_path, monkeypatch):
    def html(self, url):
        if url.startswith("https://x/"):
            return _ml_results(["MLA1", "MLA2"])
        if url.endswith("MLA1"):
            return "<html>vacía</html>"                   # e.g. a listing just taken down
        return '"location":{"latitude":"-34.47","longitude":"-58.51"}'
    monkeypatch.setattr(fetch._Crawler, "html", html)
    out, h = fetch.fetch_mercadolibre(_ml_cfg(["https://x/a"]), tmp_path, tmp_path / "c.json")
    cache = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))
    assert set(cache) == {"MLA1", "MLA2"} and not h.errors


# ---------------------------------------------------------------- Mercado Libre: weekly sweep (Tigre, 24/12/2026)

PIN = '"location":{"latitude":"-34.47","longitude":"-58.51"}'


def _sweep_cfg(tmp_path, **over):
    cfg = _ml_cfg(["https://x/a", "https://x/b"])
    cfg["portales"]["mercadolibre"].update({"barrido_dias": 7, "cache_barrido": str(tmp_path / "barrido.json"),
                                            "orden_fichas_usd": 1500, **over})
    return cfg


def _saved(tmp_path, **days_ago):
    """Lists saved for https://x/<name>, each with one listing."""
    (tmp_path / "barrido.json").write_text(json.dumps({f"https://x/{k}": {
        "fecha": (fetch.date.today() - timedelta(days=d)).isoformat(),
        "avisos": [{**fetch._ml_cards(_ml_results([f"MLA{k}"]))[0][0], "tipologia_busqueda": "terreno"}]}
        for k, d in days_ago.items()}), encoding="utf-8")


def _serve(monkeypatch, pages):
    asked = []

    def html(self, url):
        asked.append(url)
        self.health.pages_ok += 1
        return next((v for k, v in pages.items() if url == k), PIN)
    monkeypatch.setattr(fetch._Crawler, "html", html)
    return asked


def test_ml_saved_lists_are_used_between_sweeps(tmp_path, monkeypatch):
    _saved(tmp_path, a=6, b=2)
    asked = _serve(monkeypatch, {})
    out, h = fetch.fetch_mercadolibre(_sweep_cfg(tmp_path), tmp_path, tmp_path / "c.json")
    assert not any(u.startswith("https://x/") for u in asked) and len(asked) == 2      # only the detail pages
    assert {c["id"] for c in out} == {"MLAa", "MLAb"} and all(c["detalle"]["lat"] for c in out)
    assert not h.failed and "lista guardada" in h.warnings[0]


def test_ml_only_the_old_search_is_swept_and_saved(tmp_path, monkeypatch):
    _saved(tmp_path, a=7, b=2)
    asked = _serve(monkeypatch, {"https://x/a": _ml_results(["MLA9"])})
    out, _ = fetch.fetch_mercadolibre(_sweep_cfg(tmp_path), tmp_path, tmp_path / "c.json")
    assert asked[0] == "https://x/a" and "https://x/b" not in asked
    assert {c["id"] for c in out} == {"MLA9", "MLAb"}                     # MLAa is not published any more
    store = json.loads((tmp_path / "barrido.json").read_text(encoding="utf-8"))
    assert store["https://x/a"]["fecha"] == fetch.date.today().isoformat()


def test_ml_blocked_sweep_falls_back_to_the_saved_lists(tmp_path, monkeypatch):
    _saved(tmp_path, a=8, b=8)
    asked = _serve(monkeypatch, {"https://x/a": "<html>captcha</html>"})
    out, h = fetch.fetch_mercadolibre(_sweep_cfg(tmp_path), tmp_path, tmp_path / "c.json")
    assert asked == ["https://x/a"] and {c["id"] for c in out} == {"MLAa", "MLAb"}
    assert h.failed and any("fichas pendientes: 2 " in w for w in h.warnings)
    store = json.loads((tmp_path / "barrido.json").read_text(encoding="utf-8"))
    assert store["https://x/a"]["fecha"] != fetch.date.today().isoformat()             # still due


def test_ml_detail_pages_only_with_what_the_sweep_left(tmp_path, monkeypatch):
    pages = {"https://x/a": _ml_results(["MLA1", "MLA2"]), "https://x/b": _ml_results(["MLA3"])}
    asked = _serve(monkeypatch, pages)
    _, h = fetch.fetch_mercadolibre(_sweep_cfg(tmp_path, max_paginas_con_fichas=3), tmp_path, tmp_path / "c.json")
    assert len(asked) == 3 and any("fichas pendientes: 2 " in w for w in h.warnings)


def test_ml_detail_pages_cheapest_land_first():
    def card(i, price, total, cur="USD"):
        return {"id": i, "precio": price, "moneda": cur, "atributos_card": [f"{total} m² totales"] if total else []}
    cards = [card("caro", 900000, 1000), card("sin_sup", 1, None), card("medio", 300000, 1000),
             card("pesos", 150000000, 1000, "ARS")]
    assert [c["id"] for c in fetch._ml_cheapest_first(cards, 1500)] == ["pesos", "sin_sup", "medio", "caro"]
