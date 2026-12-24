"""Multi-municipio: config overlays, the zones engine with Tigre / San Fernando data, and the CABA engine with
recorded Ciudad 3D answers (no network)."""

import copy
import csv
import gzip
import json

import pytest
import requests
from shapely.geometry import shape

from src import motor_caba
from src.config import load_config, municipios
from tests import harness


def test_municipios_listed():
    assert {"san_isidro", "caba", "tigre", "san_fernando"} <= set(municipios())


def test_san_isidro_is_the_base_config():
    cfg = load_config()
    assert cfg["municipio"]["slug"] == "san_isidro" and cfg["municipio"]["motor"] == "zonas"
    assert cfg["productos"]["normativa_csv"] == "data/normativa_zonas.csv"
    assert not cfg["municipio"]["en_prueba"]


@pytest.mark.parametrize("slug", ["tigre", "san_fernando"])
def test_pba_overlay(slug):
    cfg = load_config(slug)
    assert cfg["municipio"]["en_prueba"]
    assert cfg["productos"]["normativa_csv"].startswith(f"municipios/{slug}/")
    assert cfg["productos"]["alias_zonas"] == {}                       # '!' replaced San Isidro's aliases
    assert "la horqueta" not in cfg["geocodificacion"]["alias_barrios"]
    assert all(slug.replace("_", "-") in u for u in cfg["portales"]["zonaprop"]["start_urls"])
    assert cfg["criterio"]["incidencia_max_usd"] == 350                 # Gonzalo, 14/11/2026


def _zonaprop_items(points):
    raw = json.loads(gzip.decompress((harness.GOLDEN / "2026-11-09_1851" / "raw_zonaprop.json.gz").read_bytes()))
    tpl = next(x for x in raw if (x.get("realEstateType") or {}).get("name") == "Terrenos")
    items = []
    for i, (lat, lon, s, price) in enumerate(points):
        it = copy.deepcopy(tpl)
        it["postingId"], it["title"] = f"P{i}", f"Lote prueba {i}"
        it["postingLocation"]["postingGeolocation"]["geolocation"] = {"latitude": lat, "longitude": lon}
        it["postingLocation"]["address"]["visibility"] = "EXACT"
        it["mainFeatures"]["CFT100"]["value"] = str(s)
        it["priceOperationTypes"][0]["prices"][0].update(amount=price, currency="USD")
        items.append(it)
    return items


def _point_in_zone(slug, zone):
    fc = json.loads((harness.GOLDEN.parent.parent / "municipios" / slug / "zonas.geojson").read_text(encoding="utf-8"))
    g = max((shape(f["geometry"]) for f in fc["features"] if f["properties"]["zona"] == zone), key=lambda g: g.area)
    c = g.representative_point()
    return c.y, c.x


def test_tigre_central_zone_is_a_multifamiliar_hit(monkeypatch, tmp_path):
    harness.offline(monkeypatch, tmp_path)
    from src import main
    cfg = load_config("tigre")
    cfg["productos"]["catastro"]["max_consultas_por_corrida"] = 0
    lat, lon = _point_in_zone("tigre", "C2a")
    rows, _ = main.process({"zonaprop": _zonaprop_items([(lat, lon, 1200, 600000), (lat, lon + 0.5, 1200, 600000)])},
                           cfg, [], [])
    hit, outside = rows
    assert hit["resultado"] == "oportunidad" and "multifamiliar" in hit["via"]
    # residential FOT of C2 is 2,5 (planilla, Gonzalo 19/11/2026); premio x1,5 because 1.200 >= 2 x 300 m2.
    # General Pacheco, C2a sector of Av. Henry Ford / Constituyentes: Ord. 4448 PB+6 -> 0,6 x 7 = 4,2 doesn't cut it
    assert hit["fot_usado"] == 3.75 and hit["fot_efectivo"] == 3.75 and hit["m2_construibles"] == 4500
    assert "condiciones_ord_4448 (accesos solo por la avenida; 30% absorbente)" in hit["alertas"]
    assert "premio_ley_8912_aplicado" in hit["flags"]
    assert hit["requiere_cloaca"] and "requiere_cloaca_para_max" in hit["flags"]    # C1-C4: Gonzalo, 14/11
    assert "requiere_cloaca_multifamiliar" not in hit["flags"]
    assert outside["motivo_descarte"] == "fuera_del_partido"
    small = main.process({"zonaprop": _zonaprop_items([(lat, lon, 500, 300000)])}, cfg, [], [])[0][0]
    assert small["fot_usado"] == 2.5 and "premio_ley_8912_aplicado" not in small["flags"]   # 500 < 2 parcelas


def _tigre_row(monkeypatch, tmp_path, lat, lon, s, price, text=""):
    harness.offline(monkeypatch, tmp_path)
    from src import main
    cfg = load_config("tigre")
    cfg["productos"]["catastro"]["max_consultas_por_corrida"] = 0
    items = _zonaprop_items([(lat, lon, s, price)])
    items[0]["descriptionNormalized"] = text
    return main.process({"zonaprop": items}, cfg, [], [])[0][0]


def test_tigre_height_sector_of_ord_4448_cuts_the_premio(monkeypatch, tmp_path):
    """R6 in sector 2-R6-PB4-10 (Av. Italia, Montes de Oca, Tren de la Costa, Brandsen): PB+4 -> 0,6 x 5 = 3,0
    instead of the premio's 3,6 (2.000 m2 >= 2 x 800 m2)."""
    r = _tigre_row(monkeypatch, tmp_path, -34.423447396218094, -58.57337838275734, 2000, 500000)
    assert r["zona_fot_usado"] == "R6" and r["fot_usado"] == 3.6
    assert r["fot_efectivo"] == 3.0 and r["m2_construibles"] == 6000
    assert "PB+4 (sector 2-R6-PB4-10" in r["limite_fot"]


def test_tigre_density_caps_c5(monkeypatch, tmp_path):
    """C5 (FOT 1,8, 400 hab/ha): 400 x 30 m2/hab / 10.000 = 1,2 (Gonzalo, 19/11/2026: 30 m2 per inhabitant)."""
    lat, lon = _point_in_zone("tigre", "C5")
    r = _tigre_row(monkeypatch, tmp_path, lat, lon, 2000, 300000, "Lote con proyecto aprobado y planos")
    assert r["zona_fot_usado"] == "C5" and r["fot_usado"] == 1.8
    assert r["fot_efectivo"] == 1.2 and r["m2_construibles"] == 2400 and "densidad 400" in r["limite_fot"]
    assert "proyecto_aprobado_previo" in r["flags"]                    # Ord. 4448 art. 17.1


def test_tigre_r2_r3_r5_multifamiliar_with_sewers():
    """Planillas (Gonzalo, 19/11/2026): R2, R3 and R5 admit multifamiliar with water and sewers, 400 hab/ha."""
    from src.evaluate import multifamiliar, units
    tigre = _normativa("tigre")
    p = load_config("tigre")["productos"]
    for z in ("R2a", "R2c", "R3a", "R5"):
        assert multifamiliar(tigre[z], 1500, p) == "Sí" and "requiere_cloaca_multifamiliar" in tigre[z]["flags"]
        u = units(tigre[z], 2000, None, p)
        assert u["multifamiliar_unidades"] == 20 and u["requiere_cloaca"]        # 400 hab/ha x 0,2 ha / 4
    assert multifamiliar(tigre["R1u"], 599, p) == "No" and multifamiliar(tigre["R1u"], 600, p) == "Sí"
    assert units(tigre["R1u"], 900, None, p)["multifamiliar_unidades"] == 3       # 1 vivienda cada 300 m2
    assert {tigre[z]["fot"] for z in ("C2a", "C2b", "TC")} == {"2.5"}


def _normativa(slug):
    path = harness.GOLDEN.parent.parent / "municipios" / slug / "normativa_zonas.csv"
    with open(path, encoding="utf-8") as fh:
        return {row["zona"]: row for row in csv.DictReader(fh)}


def test_multifamiliar_decisions_of_gonzalo():
    """Zones checked by Gonzalo in each code (14/11/2026)."""
    from src.evaluate import multifamiliar, units
    tigre, sf = _normativa("tigre"), _normativa("san_fernando")
    p = load_config("tigre")["productos"]
    assert all("requiere_cloaca_multifamiliar" in tigre[z]["flags"] for z in ("C1", "C2a", "C2b", "C3", "C4a", "C4c"))
    assert "requiere_cloaca" not in tigre["C5"]["flags"]
    assert multifamiliar(tigre["R4"], 999, p) == "No" and multifamiliar(tigre["R4"], 1000, p) == "Sí"
    assert units(tigre["R4"], 800, None, p)["multifamiliar_unidades"] is None
    assert units(tigre["R4"], 2000, None, p)["multifamiliar_unidades"] == 20         # 400 hab/ha x 0,2 ha / 4 (planilla)
    assert {sf[z]["multifamiliar"] for z in ("C3", "C3A")} == {"Sí"}
    assert {sf[z]["multifamiliar"] for z in ("R3", "R3A", "R3B", "R4")} == {"No"}


# ---------------------------------------------------------------- CABA (recorded answers of 14/11/2026)

PARCEL = {"smp": "039-087-007", "direccion": "MOLDES 2477", "superficie_total": "617.00", "frente": "13.93"}
BUILDABLE = {"sup_max_edificable": 0, "sup_edificable_planta": 613.79, "altura_max": [31.2, 0, 0, 0],
             "altura_max_plano_limite": 38.0, "plusvalia": {"incidencia_uva": 420.0, "alicuota": 0.35, "distrito_cpu": "C2"},
             "fot": {"fot_medianera": 5.0, "fot_perim_libre": 7.0, "fot_semi_libre": 5.0},
             "parcelas_linderas": {"aph_linderas": False, "smp_linderas": ["039-087-006", "039-087-008"]},
             "catalogacion": {"proteccion": None},
             "distrito_especial": [], "tipica": "T", "afectaciones": {"riesgo_hidrico": 1}, "superficie_parcela": 613.8}
PLUS = {"plusvalia_em": 111925.8, "plusvalia_pl": 0, "plusvalia_sl": 111925.8, "incidencia_uva": 420.0}
UVA = {"results": [{"detalle": [{"fecha": "2026-11-14", "valor": 2196.12}]}]}
NEIGHBOURS = {"039-087-006": {"smp": "039-087-006", "pisos_sobre_rasante": "12"},      # taller than C.M. 31,2 m
              "039-087-008": {"smp": "039-087-008", "pisos_sobre_rasante": "2"}}


class FakeResp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


@pytest.fixture
def caba(monkeypatch, tmp_path):
    def get(self, url, params=None, **kw):
        if "catastro/parcela" in url and "smp" in params:
            return FakeResp(NEIGHBOURS.get(params["smp"], {}))
        if "catastro/parcela" in url:
            return FakeResp(PARCEL if params["lat"] < -34.5 else {})
        if "seccion_edificabilidad" in url:
            return FakeResp(BUILDABLE)
        if "calcular_plusvalia" in url:
            return FakeResp(PLUS)
        if "bcra" in url:
            return FakeResp(UVA)
        raise requests.ConnectionError(url)
    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.setattr(motor_caba.time, "sleep", lambda s: None)
    monkeypatch.setattr(motor_caba, "dolar_mep", lambda ncfg: {"venta": 1580.9})
    cfg = load_config("caba")
    cfg["caba"]["cache"] = str(tmp_path / "cache_caba.json")
    return cfg


def test_caba_hit_with_plusvalia(caba):
    health = []
    rows = motor_caba.process({"zonaprop": _zonaprop_items([(-34.5600, -58.4620, 617, 1500000)])}, caba, health)
    r = rows[0]
    assert r["smp"] == "039-087-007" and r["parcela_coincide"]
    # the FOT only sets the plusvalía: entre medianeras (5), not the 7 of perímetro libre
    assert r["fot_usado"] == 5.0 and r["tipo_fot"] == "medianera"
    # C.M. 31,2 m: PB+9 at 2,90 m + 2 set-backs (44 m deep: 2 m and 8 m shorter) + basamento; 13,93 m front -> 0,75
    plan, net = 613.79, 613.79 * 0.75
    m2 = net * 10 + net * ((plan / 13.93 - 2) + (plan / 13.93 - 8)) / (plan / 13.93) + (617 - plan) * 0.75 * 2
    assert r["pisos"] == "PB+9 + 2 retiros + basamento" and r["eficiencia_planta"] == 0.75
    assert r["m2_construibles"] == round(m2)
    plus_uva = (0.8 * m2 - 5.0 * 617) * 420.0 * 0.35                    # Ley 6062 / 6710: 80% of the m2
    assert r["plusvalia_uva"] == round(plus_uva) and r["m2_sin_plusvalia"] == round(5.0 * 617 / 0.8)
    assert r["plusvalia_usd"] == round(plus_uva * 2196.12 / 1580.9)
    assert r["incidencia_total_usd_m2"] > r["incidencia_usd_m2"]
    assert r["resultado"] == "oportunidad" and r["ratio_incidencia"] <= 0.8
    assert "riesgo_hidrico" in r["flags"]
    assert r["potencial_extra"].startswith("potencial extra, revisar por completamiento y esquina")
    assert "039-087-006" in r["potencial_extra"] and "039-087-008" not in r["potencial_extra"]
    assert health[-1]["portal"] == "Ciudad 3D" and not health[-1]["falla"]


def test_caba_envelope_floors_per_unit(caba):
    """2,90 m between floors (Gonzalo, 19/11/2026): PB+12 / +9 / +6 / +4 with 2 set-backs; USAB PB+4 / +3 / +2."""
    k = caba["caba"]
    table = {(38, 45): "PB+12 + 2 retiros", (31.2, 38.2): "PB+9 + 2 retiros", (22.8, 29.8): "PB+6 + 2 retiros",
             (17.2, 24.2): "PB+4 + 2 retiros", (14.6, 14.6): "PB+4", (12, 12): "PB+3", (9, 9): "PB+2"}
    for (h, limit), label in table.items():
        assert motor_caba.envelope(375, 187.5, h, limit, None, k)["pisos"] == label
    # typical 8,66 x 43,30 lot in U.S.A.M.: 5 full floors + set-backs of 19,65 and 13,65 m depth, efficiency 0,85
    e = motor_caba.envelope(375, 187.5, 17.2, 24.2, 8.66, k)
    depth = 187.5 / 8.66
    assert e["eficiencia"] == 0.85
    assert e["m2"] == pytest.approx(187.5 * 0.85 * (5 + ((depth - 2) + (depth - 8)) / depth))


def test_caba_no_plusvalia_up_to_125_percent_of_the_fot(caba):
    small = dict(BUILDABLE, altura_max=[9.0, 0, 0, 0], altura_max_plano_limite=9.0)      # U.S.A.B. 0: PB+2
    caba["caba"]["m2_construibles_min"] = 0
    c3d = motor_caba.Ciudad3D(caba)
    c3d.cache["smp"]["039-087-007"] = small
    r = motor_caba.normalize(motor_caba.from_zonaprop(_zonaprop_items([(-34.56, -58.462, 617, 300000)])[0]), caba)
    motor_caba.evaluate(r, c3d, caba, 1580.9)
    assert r["m2_construibles"] < 1.25 * 5.0 * 617 and r["plusvalia_uva"] == 0


def test_caba_expensive_lot_is_discarded(caba):
    rows = motor_caba.process({"zonaprop": _zonaprop_items([(-34.5600, -58.4620, 617, 6000000)])}, caba, [])
    assert rows[0]["resultado"] == "descartado" and rows[0]["motivo_descarte"] == "incidencia_alta"


def test_caba_outside_the_city(caba):
    rows = motor_caba.process({"zonaprop": _zonaprop_items([(-34.47, -58.51, 900, 500000)])}, caba, [])
    assert rows[0]["motivo_descarte"] == "fuera_del_municipio"


def test_caba_geocoder_sends_street_and_number_apart(monkeypatch, caba):
    """First night run (17/11/2026): USIG answered the JSON string "Parametros incorrectos." and the run crashed."""
    sent = []

    def get(self, url, params=None, **kw):
        sent.append(params)
        if params.get("altura") is None:
            return FakeResp("Parametros incorrectos.")
        if params["calle"] == "Falsa":
            return FakeResp({"Normalizacion": {"TipoResultado": "ErrorCalleInexistente"}})
        return FakeResp({"GeoCodificacion": {"x": "100081.854642", "y": "107665.100091"}})
    monkeypatch.setattr(requests.Session, "get", get)
    c3d = motor_caba.Ciudad3D(caba)
    lat, lon = c3d.geocode("Av. Cabildo al 1200, Belgrano")
    assert sent[-1] == {"calle": "Av. Cabildo", "altura": 1200, "desambiguar": 1}
    assert -34.6 < lat < -34.5 and -58.5 < lon < -58.4
    assert c3d.geocode("Falsa 123") is None and c3d.geocode("Palermo") is None
    monkeypatch.setattr(requests.Session, "get", lambda self, url, params=None, **kw: FakeResp("Parametros incorrectos."))
    assert c3d.geocode("Moldes 2477") is None                          # a string answer: no position, no crash


def test_caba_geocoder_error_string_on_a_round_number(monkeypatch, caba):
    """CABA error #13 (24/12/2026): for "Plaza Al 4400" USIG answers "GeoCodificacion": "ErrorCalleInexistente" (a
    string, not {x, y}): the listing was lost with an AttributeError. Asked again in the middle of the block."""
    sent, known = [], {"Plaza": {4450}, "Sin Suerte": set()}
    usual = requests.Session.get

    def get(self, url, params=None, **kw):
        if "normalizar_y_geocodificar" not in url:
            return usual(self, url, params, **kw)
        sent.append((params["calle"], params["altura"]))
        ok = params["altura"] in known[params["calle"]]
        return FakeResp({"Normalizacion": {"TipoResultado": "DireccionNormalizada"},
                         "GeoCodificacion": {"x": "97623.9056737", "y": "108715.365736"} if ok else "ErrorCalleInexistente"})
    monkeypatch.setattr(requests.Session, "get", get)

    items = _zonaprop_items([(None, None, 617, 1500000)] * 3)
    for it, address in zip(items, ("Plaza Al 4400", "Sin Suerte Al 4400", "Sin Suerte 4417")):
        it["postingLocation"]["address"]["name"] = address
    health = []
    found, lost, exact = motor_caba.process({"zonaprop": items}, caba, health)
    assert found["flag_confianza"] == "geocodificada" and found["smp"]
    assert -34.56 < found["lat_usada"] < -34.54 and -58.50 < found["lon_usada"] < -58.48         # Saavedra
    assert lost["motivo_descarte"] == exact["motivo_descarte"] == "sin_ubicacion"                # a clear reason
    # an exact number isn't moved to another one
    assert sent == [("Plaza", 4400), ("Plaza", 4450), ("Sin Suerte", 4400), ("Sin Suerte", 4450), ("Sin Suerte", 4417)]
    assert not health[-1]["falla"]


def test_caba_generic_pin_is_located_by_address(caba):
    """18/11/2026: Mendoza lots loaded as 'Capital Federal' all sat on the portal's default pin."""
    pts = [(-34.5600, -58.4620, 617, 1500000)] * 4
    items = _zonaprop_items(pts)
    for i, it in enumerate(items):
        it["postingLocation"]["address"]["name"] = f"Calle Inventada {100 + i}"
    rows = motor_caba.process({"zonaprop": items}, caba, [])
    assert all(r["pin_generico"] for r in rows)
    assert {r["motivo_descarte"] for r in rows} == {"sin_ubicacion"}     # the test geocoder doesn't know them
    one = motor_caba.process({"zonaprop": _zonaprop_items(pts[:1])}, caba, [])[0]
    assert not one.get("pin_generico") and one["resultado"] == "oportunidad"


def test_caba_retries_a_503_and_recovers_after_an_outage(monkeypatch, caba):
    calls = {"n": 0}

    class Resp(FakeResp):
        def __init__(self, data, code=200):
            super().__init__(data)
            self.status_code = code

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError(f"{self.status_code} Server Error")

    def get(self, url, params=None, **kw):
        calls["n"] += 1
        if calls["n"] <= 30:                                   # an outage longer than the retries
            raise requests.ConnectionError("reset")
        return Resp(BUILDABLE)
    monkeypatch.setattr(requests.Session, "get", get)
    c3d = motor_caba.Ciudad3D(caba)
    for _ in range(20):
        try:
            c3d.buildable("039-087-007")
            break
        except RuntimeError:
            pass
    assert c3d.cache["smp"]["039-087-007"] == BUILDABLE and c3d.recoveries >= 1


class _FakeC3D:
    """parcel_by_smp / buildable from dicts, for match_parcels."""
    def __init__(self, cats, builds):
        self.cats, self.builds = cats, builds

    def parcel_by_smp(self, smp):
        return self.cats.get(smp)

    def buildable(self, smp):
        return self.builds.get(smp, {"sup_edificable_planta": 0})


def test_caba_match_parcels_neighbour_or_several_lots(caba):
    """Gonzalo, 20/11/2026: a listing whose surface isn't the pin's parcel is matched with the neighbours."""
    k = caba["caba"]
    pin = {"smp": "A", "superficie_total": "200", "smp_anterior": "B", "smp_siguiente": "C"}
    e = {"parcelas_linderas": {"smp_linderas": ["D"]}}
    cats = {"B": {"smp": "B", "superficie_total": "410"}, "C": {"smp": "C", "superficie_total": "190"},
            "D": {"smp": "D", "superficie_total": "150"}}
    fake = _FakeC3D(cats, {})
    m = motor_caba.match_parcels(pin, e, 400, fake, k)                  # B alone (410 ~ 400): the pin was misplaced
    assert m["tipo"] == "vecina" and m["parcelas"][0][0]["smp"] == "B"
    m = motor_caba.match_parcels(pin, e, 540, fake, k)                  # A + C + D = 540: three lots together
    assert m["tipo"] == "varias" and {x[0]["smp"] for x in m["parcelas"]} == {"A", "C", "D"} and m["superficie"] == 540
    assert motor_caba.match_parcels(pin, e, 3000, fake, k) is None      # nothing near adds up: no match


def test_caba_unmatched_parcel_is_at_most_casi(monkeypatch, caba):
    """A cheap lot whose surface matches no parcel combination stays as casi (Gonzalo, 20/11/2026)."""
    big = dict(PARCEL, superficie_total="200.00", smp_anterior="", smp_siguiente="")
    monkeypatch.setattr(motor_caba.Ciudad3D, "parcel", lambda self, lat, lon: big)
    monkeypatch.setattr(motor_caba.Ciudad3D, "parcel_by_smp", lambda self, smp: None)
    rows = motor_caba.process({"zonaprop": _zonaprop_items([(-34.5600, -58.4620, 617, 1500000)])}, caba, [])
    r = rows[0]
    assert not r["parcela_coincide"] and not r.get("emparejamiento")
    assert r["resultado"] == "casi" and "parcela sin emparejar" in r["via"]


@pytest.mark.parametrize("title, loose", [("Lote prueba", True), ("Venta 2 lotes linderos", False)])
def test_caba_sum_of_parcels_needs_several_lots_in_the_text(monkeypatch, caba, title, loose):
    """CABA errors #2, #6 (23/11/2026): pin + neighbours summing an inflated surface is a coincidence unless the
    listing says it sells several lots."""
    monkeypatch.setattr(motor_caba.Ciudad3D, "parcel_by_smp", lambda self, smp: {
        "smp": smp, "superficie_total": "600.00", "frente": "13"} if smp == "039-087-006" else None)
    items = _zonaprop_items([(-34.5600, -58.4620, 1217, 300000)])
    items[0]["title"] = title
    r = motor_caba.process({"zonaprop": items}, caba, [])[0]
    assert r["emparejamiento"] == "varias"
    assert ("suma_de_parcelas_sin_mencion" in r["alertas"]) == loose
    if loose:
        assert r["resultado"] != "oportunidad"


def test_caba_pin_far_from_its_barrio_is_at_most_casi():
    """CABA error #1 (23/11/2026): a Congreso lot with its pin on Av. Cabildo, 8,5 km from the other Congreso pins."""
    def row(i, lat, lon, direccion="", catastro=""):
        return {"id": i, "barrio": "Congreso", "lat": lat, "lon": lon, "direccion": direccion,
                "direccion_catastro": catastro, "resultado": "oportunidad", "via": "multifamiliar", "alertas": []}
    rows = [row(f"c{i}", -34.609 + i * 0.001, -58.392) for i in range(5)]
    rows += [row("lejos", -34.558, -58.460, catastro="CABILDO AV. 2495"),
             row("confirmado", -34.558, -58.460, direccion="Cabildo al 2400", catastro="CABILDO AV. 2495")]
    motor_caba._demote_far_pins(rows, motor_caba._far_from_barrio(rows, 2.5))
    res = {r["id"]: r["resultado"] for r in rows}
    assert res["lejos"] == "casi" and res["confirmado"] == "oportunidad" and res["c0"] == "oportunidad"


def test_caba_match_ignores_repeated_smp_and_checks_the_front(caba):
    """CABA error #4: '007a' (Ciudad 3D) and '007A' (catastro) are the same parcel, never counted twice.
    Errors #1, #2, #5: a casual sum of parcels with several times the listing's front is not the lot."""
    k = caba["caba"]
    pin = {"smp": "X-1", "superficie_total": "600", "frente": "17", "smp_anterior": "X-2A", "smp_siguiente": ""}
    e = {"parcelas_linderas": {"smp_linderas": ["X-2a"]}}
    fake = _FakeC3D({"X-2a": {"smp": "X-2A", "superficie_total": "970", "frente": "20"},
                     "X-2A": {"smp": "X-2A", "superficie_total": "970", "frente": "20"}}, {})
    assert motor_caba.match_parcels(pin, e, 2540, fake, k) is None                 # 600 + 970 + 970 needs 007A twice
    assert motor_caba.match_parcels(pin, e, 1570, fake, k)["tipo"] == "varias"      # 600 + 970, no front stated
    assert motor_caba.match_parcels(pin, e, 1570, fake, k, front=8) is None         # 37 m of front for an 8 m lot


def test_caba_parcels_in_ph_are_never_part_of_the_lot(caba):
    """CABA error #11 (Gonzalo, 01/12/2026): 'Montevideo al 1600', a 2.000 m2 terreno summed as Guido 1612 (PB+21,
    77 UF) + Montevideo 1562 (PB+13, 444 UF). A parcel in propiedad horizontal can't be bought from one owner."""
    k = caba["caba"]
    pin = {"smp": "A", "superficie_total": "890", "smp_anterior": "B", "smp_siguiente": "C"}
    e = {"parcelas_linderas": {"smp_linderas": []}}
    tower = {"smp": "B", "superficie_total": "1380", "propiedad_horizontal": "Si", "pisos_sobre_rasante": "13",
             "unidades_funcionales": "444"}
    house = {"smp": "C", "superficie_total": "420", "propiedad_horizontal": "No"}
    assert motor_caba.in_ph(tower) == "PB+13, 444 UF" and not motor_caba.in_ph(house)
    r = {}
    assert motor_caba.match_parcels(pin, e, 2270, _FakeC3D({"B": tower, "C": house}, {}), k, None, r) is None
    assert r["vecinas_en_ph"] == ["B (PB+13, 444 UF)"]
    assert motor_caba.match_parcels(pin, e, 1310, _FakeC3D({"B": tower, "C": house}, {}), k)["tipo"] == "varias"
    # the pin on a building in PH: no sum with it, but a single-owner neighbour can still be the lot
    pin_ph = {**pin, "propiedad_horizontal": "Si", "pisos_sobre_rasante": "21", "unidades_funcionales": "77"}
    assert motor_caba.match_parcels(pin_ph, e, 1310, _FakeC3D({"B": tower, "C": house}, {}), k) is None
    m = motor_caba.match_parcels(pin_ph, e, 420, _FakeC3D({"B": tower, "C": house}, {}), k)
    assert m["tipo"] == "vecina" and m["parcelas"][0][0]["smp"] == "C"


def test_caba_pin_on_a_ph_building_is_at_most_casi(monkeypatch, caba):
    """CABA error #11: the pin's parcel matches the surface but is in PH -> kept as the lot, at most casi."""
    ph = dict(PARCEL, propiedad_horizontal="Si", pisos_sobre_rasante="9", unidades_funcionales="40",
              smp_anterior="", smp_siguiente="")
    monkeypatch.setattr(motor_caba.Ciudad3D, "parcel", lambda self, lat, lon: ph)
    monkeypatch.setattr(motor_caba.Ciudad3D, "parcel_by_smp", lambda self, smp: None)
    r = motor_caba.process({"zonaprop": _zonaprop_items([(-34.5600, -58.4620, 617, 1500000)])}, caba, [])[0]
    assert r["parcela_coincide"] and r["resultado"] == "casi" and "propiedad horizontal" in r["via"]
    assert "parcela_en_PH" in r["alertas"] and "PB+9, 40 UF" in r["alertas"]


def test_caba_covered_area_rule_still_works_on_a_ph_parcel(caba):
    """Mario Bravo 294 (PB+1, 6 UF): the listing's 356 m2 are the catastro's 355 covered on a 154 m2 lot. The surface
    correction holds even if the parcel is in PH (found reprocessing error #11)."""
    r = {"direccion": "Mario Bravo 300", "superficie_cubierta_m2": 356}
    pin = {"direccion": "BRAVO, MARIO 294", "superficie_total": "154", "superficie_cubierta": "355",
           "propiedad_horizontal": "Si", "pisos_sobre_rasante": "1", "unidades_funcionales": "6"}
    assert motor_caba.listed_covered(r, pin, 356, caba["caba"])


def test_caba_listed_surface_is_the_catastro_covered_area(caba):
    """CABA error #10 (24/11/2026): 'Casa en Palermo Soho', 365 m2 tot. / 345 cub. on Cabrera 5246, a 200 m2 lot with
    354 m2 covered in the catastro. The listing's surface is the covered area: the lot is the catastro's, never the
    330 m2 neighbour on Godoy Cruz that happened to fit the 365."""
    k = caba["caba"]
    r = {"direccion": "José A. Cabrera al 5200", "superficie_cubierta_m2": 345}
    pin = {"direccion": "CABRERA, JOSE A. 5246", "superficie_total": "200.00", "superficie_cubierta": "354.00"}
    assert motor_caba.listed_covered(r, pin, 365, k)
    assert not motor_caba.listed_covered({**r, "direccion": "Godoy Cruz 1500"}, pin, 365, k)      # another street
    assert not motor_caba.listed_covered(r, {**pin, "superficie_total": "370"}, 365, k)          # the lot is the surface
    # error #9: the neighbour on the listing's street whose covered m2 is the listing's, not the one closest in lot
    p = {"smp": "019-008-017B", "direccion": "GASCON 1269", "superficie_total": "345", "frente": "8.72",
         "smp_anterior": "", "smp_siguiente": ""}
    e = {"parcelas_linderas": {"smp_linderas": ["019-008-019", "019-008-020"]}}
    fake = _FakeC3D({"019-008-019": {"smp": "019-008-019", "direccion": "CABRERA, JOSE A. 3965", "superficie_total": "594",
                                     "superficie_cubierta": "962", "frente": "9.8"},
                     "019-008-020": {"smp": "019-008-020", "direccion": "CABRERA, JOSE A. 3957", "superficie_total": "525",
                                     "superficie_cubierta": "562", "frente": "8.66"}}, {})
    g = motor_caba.match_parcels(p, e, 562, fake, k, None, {"direccion": "CABRERA 3959", "superficie_cubierta_m2": 562})
    assert g["parcelas"][0][0]["smp"] == "019-008-020" and g.get("cubierta") and g["superficie"] == 525


def test_caba_covered_rule_ignores_cross_streets_and_text_corrections(caba):
    """Galpón #9 after the text fix (24/11/2026): 'CABRERA 3959. Entre Gascon y ...' is not on Gascón, and a surface
    already corrected to the lot from the text is not the covered area of any parcel."""
    k = caba["caba"]
    gascon = {"direccion": "GASCON 1269", "superficie_total": "345", "superficie_cubierta": "503"}
    r = {"direccion": "CABRERA 3959. Entre Gascon y F. AcuÑa De Figueroa", "superficie_cubierta_m2": 562}
    assert not motor_caba.listed_covered(r, gascon, 525, k)
    cabrera = {"direccion": "CABRERA, JOSE A. 3957", "superficie_total": "400", "superficie_cubierta": "520"}
    assert motor_caba.listed_covered(r, cabrera, 525, k)
    assert not motor_caba.listed_covered({**r, "superficie_aviso_m2": 562}, cabrera, 525, k)
