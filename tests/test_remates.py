"""Remates judiciales del Boletín Oficial (src/remates.py). Edictos de ejemplo armados con la estructura de los
reales de la Sección Judicial, con nombres, montos y números inventados."""

import json
from datetime import date

from src import remates

LOTE = """POR 2 DÍAS - El Juzgado de Primera Instancia en lo Civil y Comercial N° 9 del Departamento Judicial de San
Isidro, Secretaría Única, comunica por dos días en autos caratulados: "BANCO EJEMPLO S.A. c/ PEREZ JUAN s/ Ejecución
Hipotecaria" (Expte. SI-1111-2020), que el martillero Juan Gómez subastará en forma electrónica el 100% del inmueble
ubicado en la calle Inventada 1234, Localidad de Martínez, Partido de San Isidro. Nomenclatura Catastral: Circ. III,
Secc. B, Manz. 45, Parc. 12. Matrícula 12345 (097). Partida 097-012345-6. Base: U$S 250.000. Depósito en garantía:
5% de la base. Seña 30%. Deudas: ARBA $ 1.234.567 al 10/08/2025; Municipalidad de San Isidro $ 456.789 al 12/08/2025;
AySA $ 98.765 al 01/08/2025. Ocupado por el demandado y su grupo familiar. Visitas: 29 y 30 de septiembre de 2025 de
10 a 12 hs. La subasta comenzará el 10 de octubre de 2025 a las 10 hs y finalizará el 23 de octubre de 2025 a las
10 hs. San Isidro, 1 de septiembre de 2025. sep. 5 v. sep. 8"""

DEPTO = """POR 2 DÍAS - El Juzgado Civil y Comercial N° 3 del Departamento Judicial de San Isidro comunica en autos
"CONSORCIO EJEMPLO c/ GARCIA s/ Ejecución de expensas" que se subastará electrónicamente la Unidad Funcional N° 7,
piso 2°, del inmueble sito en la calle Falsa 456, Partido de San Isidro. Partida 097-054321-0. Base $ 30.000.000.
La subasta comenzará el 3/11/2025 y finalizará el 17/11/2025. oct. 6 v. oct. 7"""

MITAD = """POR 2 DÍAS - Juzgado Civil y Comercial N° 1 del Departamento Judicial de San Isidro. Autos "X c/ Y s/
División de condominio": se subastará el 50% indiviso del inmueble ubicado en la calle Otra 789, Partido de San
Isidro, Partida 097-011111-1. Base U$S 100.000. Finalizará el 20/11/2025. oct. 8 v. oct. 9"""

TIGRE = """POR 2 DÍAS - Juzgado Civil y Comercial N° 2 del Departamento Judicial de San Isidro: subasta del inmueble
de la calle Lejana 10, Partido de Tigre, Partida 057-022222-2. Base U$S 80.000. oct. 8 v. oct. 9"""

AUTO = """POR 1 DÍA - Juzgado Comercial: el martillero rematará un automotor marca Ejemplo dominio AAA111, sin base.
oct. 8 v. oct. 8"""

PAGE = "BOLETÍN OFICIAL DE LA PROVINCIA DE BUENOS AIRES\nLa Plata > lunes 06 de octubre de 2025\nSECCIÓN JUDICIAL > página 1\n" \
       + "\n".join([LOTE, DEPTO, MITAD, TIGRE, AUTO])


def test_split_by_publication_range():
    parts = remates.split_edictos(PAGE)
    assert len(parts) == 5 and parts[0].endswith("sep. 5 v. sep. 8") and parts[-1].startswith("POR 1 DÍA")


def test_section_header():
    assert remates.section_info(PAGE) == ("judicial", "2025-10-06")


def test_parse_whole_lot():
    r = remates.parse_remate(LOTE, "097")
    assert r["partidas"] == ["097012345"]
    assert r["inicio"] == "2025-10-10" and r["fin"] == "2025-10-23"
    assert r["base"].startswith("u$s 250.000")
    assert r["problema_unidad"] == ""
    assert [d.split(":")[0] for d in r["deudas"]] == ["ARBA", "Municipio", "AySA"]
    assert "Juzgado de Primera Instancia" in r["juzgado"] and "BANCO EJEMPLO" in r["autos"]
    assert r["direccion"].startswith("Inventada 1234")
    assert r["ocupacion"].startswith("ocupado")


def test_not_whole_units_are_flagged():
    assert remates.parse_remate(DEPTO, "097")["problema_unidad"] == "unidad funcional"
    assert remates.parse_remate(MITAD, "097")["problema_unidad"].startswith("se remata el 50%")
    assert remates.whole_unit_problem("se subasta el inmueble, cochera incluida") == "cochera"
    assert remates.whole_unit_problem("Departamento Judicial de San Isidro, el 100% indiviso del lote") == ""
    assert remates.whole_unit_problem("un departamento de 3 ambientes") == "departamento"


def test_other_partidos_and_non_real_estate_are_ignored():
    assert remates.parse_remate(TIGRE, "097") is None
    assert remates.parse_remate(AUTO, "097") is None


def test_partida_formats():
    assert remates.partidas("Partida Inmobiliaria N° 97-5988", "097") == ["097005988"]
    assert remates.partidas("partida 059885 (097)", "097") == ["097059885"]
    assert remates.partidas("Partido de San Isidro, partida 59885", "097") == ["097059885"]
    assert remates.partidas("partida 59885", "097") == []


def test_ingest_keeps_only_the_partido(tmp_path):
    cache = {"ultimo_id": None, "remates": {}, "secciones_judiciales": {}}
    kind, iso, n = remates.ingest(cache, 15000, PAGE, "097")
    assert (kind, iso, n) == ("judicial", "2025-10-06", 3)            # lote, depto and 50%: all of San Isidro
    assert remates.ingest(cache, 15000, PAGE, "097")[2] == 0          # same section again: nothing new


class FakePadron:
    def __init__(self):
        self.parcels = [{"pda": "097012345", "cca": "A" * 42}, {"pda": "097099999", "cca": "B" * 42},
                        {"pda": "097077777", "cca": "C" * 42}]


def _cfg(tmp_path, cache):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "cache_remates.json").write_text(json.dumps(cache), encoding="utf-8")
    (tmp_path / "data" / "ph.json").write_text(json.dumps({"subparcelas": {"C" * 42: 12}}), encoding="utf-8")
    return {"remates": {"activo": True, "cache": "data/cache_remates.json", "m2_construibles_min": 1000,
                        "boletin": {"url_seccion": "https://bo/{id}"}},
            "englobamiento": {"ph_archivo": "data/ph.json"}}


def test_map_takes_only_whole_parcels_over_the_minimum(tmp_path):
    def rem(pda, fin="2025-10-23", prob=""):
        return {"partidas": [pda], "fin": fin, "problema_unidad": prob, "texto": "x", "seccion_id": 1,
                "fecha_boletin": "2025-10-06"}
    cache = {"remates": {"ok": rem("097012345"), "chico": rem("097099999"), "ph": rem("097077777"),
                         "uf": rem("097054321"), "texto": rem("097012345", prob="unidad funcional"),
                         "cerrado": rem("097012345", fin="2025-09-01")}}
    cfg = _cfg(tmp_path, cache)
    props = [["097012345", 600, 1800.0], ["097099999", 400, 700.0], ["097077777", 900, 2500.0]]
    by_pda = {"097012345": [0], "097099999": [1], "097077777": [2]}
    items, review = remates.for_map(cfg, tmp_path, FakePadron(), props, by_pda, today=date(2025, 10, 10))
    assert [it["k"] for it in items] == ["ok"] and items[0]["m2"] == 1800 and items[0]["url"] == "https://bo/1"
    reasons = sorted(why for why, _ in review)
    assert reasons[0].startswith("700 m²") and any("PH" in w for w in reasons) \
        and any("unidad funcional" in w for w in reasons) and len(review) == 4


class FakeBoletin(remates.Boletin):
    """Sections 100..104 exist; 102 is the judicial one."""
    def __init__(self, cfg):
        self.c, self.requests, self.failures = cfg, 0, []

    def get(self, sid):
        self.requests += 1
        if not 100 <= sid <= 104:
            return None
        if sid == 102:
            return PAGE
        return "La Plata > lunes 06 de octubre de 2025\nSECCIÓN OFICIAL > página 1\n"


def test_update_first_run_then_incremental(tmp_path):
    cfg = {"remates": {"partido": "097", "cache": "data/c.json", "dias_atras": 100000,
                       "boletin": {"id_conocido": 100, "huecos_max": 1, "fallas_seguidas_max": 3}}}
    st = remates.update(cfg, tmp_path, log=lambda *_: None, boletin=FakeBoletin(cfg["remates"]["boletin"]))
    assert st["judiciales"] == 1 and st["remates_nuevos"] == 3 and not st["fallas"]
    cache = json.loads((tmp_path / "data" / "c.json").read_text(encoding="utf-8"))
    assert cache["ultimo_id"] == 104
    st = remates.update(cfg, tmp_path, log=lambda *_: None, boletin=FakeBoletin(cfg["remates"]["boletin"]))
    assert st["secciones"] == 0 and st["fallas"]                       # nothing new is reported, not hidden


class _Resp:
    def __init__(self, status, text):
        self.status_code, self.text = status, text
        self.content, self.headers = text.encode("utf-8"), {"content-type": "text/html"}


class _Session:
    def __init__(self, resp):
        self.resp, self.headers = resp, {}

    def get(self, url, timeout=None):
        return self.resp


def test_page_without_boletin_text_is_a_failure_not_silence():
    shell = "<html><head><script src='/app.js'></script></head><body><div id='root'></div></body></html>"
    b = remates.Boletin({"url_seccion": "https://bo/{id}", "pausa_s": 0}, session=_Session(_Resp(200, shell)))
    assert b.get(1) is None and "no trae el texto del Boletín" in b.failures[0]
    ok = remates.Boletin({"url_seccion": "https://bo/{id}"}, session=_Session(_Resp(200, "<p>menú</p>" * 50 + "<p>" + PAGE + "</p>")))
    assert ok.get(1) is not None


def test_pdf_section_two_columns_with_page_headers(tmp_path):
    """The Boletín serves each section as a PDF (HTTP 200, application/pdf, seen on Gonzalo's PC 14/12/2026)."""
    import pytest
    rl = pytest.importorskip("reportlab")                     # only to build the sample PDF
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph
    assert rl
    w, h = A4
    pdf = tmp_path / "bo.pdf"
    doc = BaseDocTemplate(str(pdf), pagesize=A4)

    def header(c, d):
        c.setFont("Helvetica", 8)
        c.drawString(30, h - 40, "BOLETÍN OFICIAL DE LA PROVINCIA DE BUENOS AIRES")
        c.drawString(30, h - 50, "La Plata > lunes 06 de octubre de 2025")
        c.drawString(30, h - 60, f"SECCIÓN JUDICIAL > página {d.page}")
    doc.addPageTemplates([PageTemplate(frames=[Frame(30, 40, (w - 70) / 2, h - 120),
                                               Frame(40 + (w - 70) / 2, 40, (w - 70) / 2, h - 120)], onPage=header)])
    doc.build([Paragraph(e.replace("\n", " ")) for e in [LOTE, DEPTO, MITAD, TIGRE, AUTO] * 6])
    text = remates.response_text(pdf.read_bytes(), "application/pdf")
    cache = {"ultimo_id": None, "remates": {}, "secciones_judiciales": {}}
    assert remates.ingest(cache, 1, text, "097") == ("judicial", "2025-10-06", 3)
    lote = [r for r in cache["remates"].values() if not r["problema_unidad"]]
    assert len(lote) == 1 and lote[0]["fin"] == "2025-10-23" and "página" not in lote[0]["texto"]


def test_a_first_run_that_read_nothing_is_not_a_starting_point(tmp_path):
    cfg = {"remates": {"partido": "097", "cache": "data/c.json", "dias_atras": 100000,
                       "boletin": {"id_conocido": 100, "huecos_max": 1, "fallas_seguidas_max": 3}}}
    remates.save_cache(tmp_path / "data" / "c.json", {"ultimo_id": 100, "remates": {}, "secciones_judiciales": {}})
    st = remates.update(cfg, tmp_path, log=lambda *_: None, boletin=FakeBoletin(cfg["remates"]["boletin"]))
    assert st["judiciales"] == 1 and st["secciones"] == 5           # read back from the top, not forward from 100


def test_partida_formats_seen_in_the_boletin():
    """As written in the Sección Judicial of 14/12/2026 (numbers changed)."""
    assert remates.partidas("Matrícula 12.932, Pda. Inmobiliaria 26.473 del partido de Chascomús (027)", "097") \
        == ["027026473"]
    assert remates.partidas("Partida Inmobiliaria: 097-016309-9, partido de San Isidro", "097") == ["097016309"]
    assert remates.partidas("Partida Inmobiliaria: 000772 (081), sito en Italia s/n", "097") == ["081000772"]
    assert remates.partidas("Partido de San Isidro. Partida 183.594. Matrícula 201.539", "097") == ["097183594"]
