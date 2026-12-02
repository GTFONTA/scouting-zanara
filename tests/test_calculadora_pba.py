"""Calculadora por parcela de la Provincia (src/calculadora_pba.py), Tigre: art. 54 y Ord. 4448 art. 12 k sobre lotes de juguete."""

import math

import pytest
from shapely.geometry import LineString, box

from src.calculadora_pba import CalculadoraPBA
from src.config import load_config


class _Padron:
    def __init__(self, parcels, streets):
        self.parcels = parcels
        self.name_geom = streets


class _Heights:
    def __init__(self, pb):
        self.pb, self.sectors = pb, []

    def cap(self, zona, localidad, lat, lon):
        if self.pb is None:
            return None
        return {"pb": self.pb, "fuente": "sector de prueba", "sin_multifamiliar": False, "condiciones": "",
                "aviso": "", "en_poligono": True, "fas": None}


def _calc(parcels, streets, pb=None, kinds=None, gradient=None, municipio="tigre"):
    cfg = load_config(municipio)
    c = CalculadoraPBA(_Padron(parcels, streets), cfg)
    c.heights = _Heights(pb)
    c.kinds = kinds or {}
    c.gradient = gradient or {}
    c.avenues, c.ave_tree = [], None
    return c


def _lot(w, depth, x0=0.0, street_gap=10.0, fronts=None):
    g = box(x0, street_gap, x0 + w, street_gap + depth)
    return {"cca": "0570" + "0" * 38, "pda": "057000001", "area": g.area, "g": g, "frentes": fronts or {"Calle A": w}}


STREET_A = LineString([(-100, 0), (200, 0)])


def test_premio_sin_altura_tope_fot():
    """R4 (sin altura fuera de la Ord. 4448), 12 x 40: el FOT con premio manda. a 5% (2 m sobre 10), b 15% (5 m de un lado, deja 7 m de
    planta), c 12% (4 m de retiro extra: 7 x 28 = 196 >= 190) y d 10%: +42%."""
    c = _calc([_lot(12, 40)], {"Calle A": STREET_A})
    res = c.calc([0], "R4", 480)
    assert res["permitido"]
    assert res["premio_art54"] == pytest.approx(0.42)
    assert res["m2"] == round(1.2 * 1.42 * 480)
    assert res["tope"] == "FOT"


def test_premio_con_altura_busca_la_mejor_planta():
    """Con PB+2 (3 niveles) la envolvente manda: lateral de 4 m (+12%), 1 m de retiro extra (+3%) y d 10%: planta
    8 x 31 = 248 m2 x 3 = 744 m2, más que con la planta más grande sin premios (288 x 3 con FOT 1,26 = 605)."""
    c = _calc([_lot(12, 40)], {"Calle A": STREET_A}, pb=2)
    res = c.calc([0], "R2a", 480)
    assert res["niveles"] == 3
    assert res["m2"] == 744
    assert res["tope"] == "envolvente"


def test_planta_minima():
    """Un lote de 8 x 30 no deja una planta tipo de 190 m2 (8 x 22 = 176): no cumple."""
    c = _calc([_lot(8, 30)], {"Calle A": STREET_A}, pb=4)
    res = c.calc([0], "R2a", 240)
    assert not res["permitido"]
    assert "190" in res["descartadas"][0]


def test_zona_sin_premio():
    """RM2 no tiene premios del art. 54: FOT 1,2 tal cual."""
    c = _calc([_lot(20, 50)], {"Calle A": STREET_A})
    res = c.calc([0], "RM2", 1000)
    assert res["permitido"] and res.get("premio_art54", 0) == 0
    assert res["m2"] == 1200


def test_esquina_ancho_lado_menor():
    """Esquina de 20 x 30: el ancho del inciso a es el lado menor (20 m: +25%)."""
    street_b = LineString([(-10, -100), (-10, 200)])
    lot = _lot(20, 30, x0=0, fronts={"Calle A": 20, "Calle B": 30})
    c = _calc([lot], {"Calle A": STREET_A, "Calle B": street_b})
    corner, width = c.corner(lot["g"], lot["frentes"])
    assert corner and width == 20
    assert c.is_corner([0])


def test_12k_ancho_de_calle_y_escalonamiento():
    """Sector PB+10 sobre una calle residencial (menos de 12 m): PB+6 por el 12 k b; la zona tiene PB+4 a PB+10 en la
    localidad y no hay avenida cerca: PB+4 por el 12 k a, y se guarda lo que daría con PB+6."""
    c = _calc([_lot(30, 60)], {"Calle A": STREET_A}, pb=10, kinds={"Calle A": {"residential"}},
              gradient={("r6", "tigre"): [4, 6, 10]})
    res = c.calc([0], "R6", 1800, "Tigre")
    assert res["niveles"] == 5
    assert any("12 k b" in n for n in res["notas"]) and any("12 k a" in n for n in res["notas"])
    assert res.get("m2_sin_escalonamiento", 0) > res["m2"]


def test_lote_pasante_no_es_esquina():
    street_c = LineString([(-100, 70), (200, 70)])
    lot = _lot(15, 50, fronts={"Calle A": 15, "Calle C": 15})
    c = _calc([lot], {"Calle A": STREET_A, "Calle C": street_c})
    assert c.corner(lot["g"], lot["frentes"]) == (False, 15)
    assert not math.isnan(c.calc([0], "R2a", 750)["m2"])


def test_altura_de_planilla_r2():
    """R2 fuera de la Ord. 4448: multifamiliar hasta 12 m con planta baja libre, 3 niveles de vivienda."""
    c = _calc([_lot(20, 50)], {"Calle A": STREET_A})
    res = c.calc([0], "R2c", 1000)
    assert res["niveles"] == 3
    assert res["tope"] in ("envolvente", "FOT")


# ---------------------------------------------------------------- San Fernando (Código 3603/91, art. 3.20)

def _sf(parcels, streets, kinds=None):
    return _calc(parcels, streets, kinds=kinds, municipio="san_fernando")


def test_sf_premio_ancho_por_tramos():
    """3.20.1.1: 2% por metro de 10 a 20 m y 1% después, hasta 25%."""
    c = _sf([_lot(15, 40)], {"Calle A": STREET_A})
    assert c._a(15, None, "R2", {}, 1) == (pytest.approx(0.10), 0.0)
    assert c._a(25, None, "R2", {}, 1)[0] == pytest.approx(0.25)
    assert c._a(20, 40, "R2", {}, 1) == (pytest.approx(0.20), pytest.approx(0.10))   # esquina: lado mayor 40 m


def test_sf_lateral_escala():
    """3.20.1.2: 3% con 4 m, 3% más por metro, 15% con 8 m."""
    c = _sf([_lot(15, 40)], {"Calle A": STREET_A})
    assert [round(c._b(x), 2) for x in (3, 4, 5, 8, 9)] == [0, 0.03, 0.06, 0.15, 0.15]


def test_sf_r2_sin_laterales_y_con_altura():
    """R2, 20 x 40: 4 niveles (11,20 m), frente 1 m, fondo (40 - 20) / 2 = 10 m. Sin separación lateral (decisión 2):
    a 20% + c 15% (5 m de retiro extra) = 35%, planta 20 x 24 = 480 m2 x 4 = 1.920 m2 (tope envolvente)."""
    c = _sf([_lot(20, 40)], {"Calle A": STREET_A})
    res = c.calc([0], "R2", 800)
    assert res["niveles"] == 4
    assert "b laterales" not in res["alternativa"]
    assert res["premio_art54"] == pytest.approx(0.35)
    assert res["m2"] == 1920 and res["tope"] == "envolvente"


def test_sf_torre_r1():
    """R1, 30 x 50: la torre (31,80 m, 10 niveles de vivienda, laterales >= 4 m) rinde más que entre medianeras."""
    c = _sf([_lot(30, 50)], {"Calle A": STREET_A}, kinds={"Calle A": {"residential"}})
    res = c.calc([0], "R1", 1500)
    assert res["alternativa"].startswith("torre de 31.8 m")
    assert res["niveles"] == 10
    assert "b laterales" in res["alternativa"]


def test_sf_c3_avellaneda():
    """C3 frentista a Av. Avellaneda: FOT 1,8 (3.5.3.3)."""
    av = LineString([(-100, 0), (200, 0)])
    lot = _lot(20, 40, fronts={"Avenida Avellaneda": 20})
    c = _sf([lot], {"Avenida Avellaneda": av})
    res = c.calc([0], "C3", 800)
    assert res["fot_zona"] == 1.8


def test_sf_fos_no_sube_con_los_premios():
    """3.20 art. 1º: los premios suben el FOT y la densidad; la huella queda en el 60% de la zona (3.5.1.2)."""
    for w, depth, zone in ((20, 25, "C1"), (20, 25, "C2"), (25, 30, "C2"), (25, 30, "C4Ue"), (25, 30, "R2")):
        res = _sf([_lot(w, depth)], {"Calle A": STREET_A}).calc([0], zone, w * depth)
        assert res["permitido"] and res["huella_m2"] <= 0.6 * w * depth + 1


def test_sf_corredor_frentista():
    """3.21: el lote frentista a la calle del corredor C2 (cuyo polígono cubre la calle) va entero a C2."""
    lot = _lot(20, 60)
    c = _sf([lot], {"Calle A": STREET_A})
    c.padron.zones = [(box(-100, -10, 200, 35), "C2"), (box(-100, 35, 200, 200), "R3")]
    assert c.corridor_zone([0], ["C2", "R3"]) == ("C2", "Calle A")
    c.padron.zones = [(box(-100, 40, 200, 200), "C2"), (box(-100, -10, 200, 40), "R3")]   # el corredor no da a la calle
    assert c.corridor_zone([0], ["C2", "R3"]) is None


def test_esquina_sin_premio_lateral_del_lado_de_la_calle():
    """En una esquina, el lado sobre la calle no es eje divisorio: no da premio por separación lateral."""
    street_b = LineString([(-10, -100), (-10, 200)])
    lot = _lot(30, 30, x0=0, fronts={"Calle A": 30, "Calle B": 30})
    c = _calc([lot], {"Calle A": STREET_A, "Calle B": street_b})
    res = c.calc([0], "R4", 900)
    assert res["esquina"]
    assert "/0 m" in res["alternativa"] or "laterales 0/" in res["alternativa"] or "b laterales" not in res["alternativa"]
    assert res["premio_art54"] <= 0.25 + 0.15 + 0.15 + 0.10 + 1e-9


# ---------------------------------------------------------------- Vicente López (C.O.U. Ord. 14.509/00, 4.3.8)

def _vl(parcels, streets, kinds=None):
    return _calc(parcels, streets, kinds=kinds, municipio="vicente_lopez")


def test_vl_premio_ancho_con_base():
    """4.3.8.1 a: más de 10 m, 10% y 3% más por metro sobre 10 m, hasta 25% (llega con 15 m)."""
    c = _vl([_lot(15, 40)], {"Calle A": STREET_A})
    assert c._a(10, None, "R2", {}, 1)[0] == 0
    assert c._a(12, None, "R2", {}, 1)[0] == pytest.approx(0.16)
    assert c._a(15, None, "R2", {}, 1)[0] == pytest.approx(0.25)
    assert c._a(30, None, "R2", {}, 1)[0] == pytest.approx(0.25)


def test_vl_tabla_lateral_y_torre_solo_por_el_exceso():
    """4.3.8.1 b: más de 4 m 10% ... 6,50 m 15%; en torre solo cuenta lo que pasa del retiro mínimo (4.4.9.3)."""
    c = _vl([_lot(15, 40)], {"Calle A": STREET_A})
    assert [c._b(x) for x in (4, 4.1, 5, 6.5, 8)] == [0, 0.10, 0.12, 0.15, 0.15]
    assert c._b(5.5, 5.5) == 0 and c._b(6, 5.5) == 0.14


def test_vl_r2_densidad_sin_laterales():
    """R2, 15 x 40, 3 pisos: sin separación lateral (decisión 2), a 25% + c 15% + d 10% = 50%; la densidad corta:
    170 x 1,5 hab/ha x 600 m2 x 30 m2/hab = 459 m2."""
    c = _vl([_lot(15, 40)], {"Calle A": STREET_A})
    res = c.calc([0], "R2", 600)
    assert res["niveles"] == 3
    assert "b laterales" not in res["alternativa"]
    assert res["premio_art54"] == pytest.approx(0.50)
    assert res["m2"] == 459 and res["tope"] == "densidad"


def test_vl_torre_t1():
    """T1, 30 x 50: la torre de 45 m (15 pisos, laterales de 5,50 m) llega al tope de 70%; la densidad corta en
    800 x 1,7 x 1.500 x 30 / 10.000 = 6.120 m2. El premio b sale de separarse más de 5,50 m."""
    c = _vl([_lot(30, 50)], {"Calle A": STREET_A})
    res = c.calc([0], "T1", 1500)
    assert res["alternativa"].startswith("torre de 45 m")
    assert res["niveles"] == 15
    assert res["premio_art54"] == pytest.approx(0.70)
    assert res["m2"] == 6120


def test_vl_c1_sobre_mitre():
    """C1 frentista a Av. Mitre: FOT 1,8, 400 hab/ha y 4 pisos (7.3.1)."""
    av = LineString([(-100, 0), (200, 0)])
    c = _vl([_lot(20, 40, fronts={"Av. Bartolomé Mitre": 20})], {"Av. Bartolomé Mitre": av})
    res = c.calc([0], "C1A", 800)
    assert res["fot_zona"] == 1.8 and res["niveles"] == 4


def test_vl_c3_lateral_voluntario_de_6_m():
    """C3: no se exigen laterales, pero si se hacen son de 6 m (7.3.3.9): el premio b solo con 6 o 6,50 m."""
    c = _vl([_lot(30, 40)], {"Calle A": STREET_A})
    res = c.calc([0], "C3", 1200)
    assert res["niveles"] == 7
    if "b laterales" in res["alternativa"]:
        assert all(float(x) >= 6 or float(x) == 0 for x in res["alternativa"].split("b laterales ")[1].split(" m")[0].split("/"))


def test_vl_patio_de_manzana_regular():
    """4.4.2.4: manzana regular de 86 x 86 m: el patio queda a 22,50 + 0,25 x 36 = 31,50 m de la línea municipal; un lote
    de 40 m de fondo deja 8,50 m de fondo (con (L - 20) / 2 serían 10 m)."""
    from shapely.strtree import STRtree
    lot = _lot(15, 40)
    block = box(0, 10, 86, 96)
    c = _vl([lot, {**lot, "g": block.difference(lot["g"])}], {"Calle A": STREET_A})
    c.padron.tree = STRtree([p["g"] for p in c.padron.parcels])
    x, how = c._patio_x(lot["g"])
    assert x == pytest.approx(31.5) and "regular" in how
    zr = c._zone_rules("R2", c.zones["R2"])
    assert c._rear(40, {**zr, "_patio_x": x}, "R2", False) == pytest.approx(8.5)
    assert c._rear(40, zr, "R2", False) == pytest.approx(10)
    assert c._rear(40, zr, "R2", True) == 0


def test_vl_zona_por_acera_altura_hasta_35_m():
    """5.3.1.1 b: C2 (4 pisos) por acera sobre la Calle A; un lote de 60 m de fondo lleva la altura de C2 hasta 35 m y la
    de R2 (3 pisos) detrás."""
    c = _vl([_lot(20, 60)], {"Calle A": STREET_A})
    c.padron.zones = [(box(-100, -10, 200, 45), "C2"), (box(-100, 45, 200, 200), "R2")]
    c.padron.zone_of = lambda geom: [("R2", 1.0)]
    c.cfg = {**c.cfg, "parcela": {**c.cfg["parcela"], "corredor_frentista": ["C2"]}}
    band, back = c._acera_band(_lot(20, 60)["g"], "C2", {"Calle A": 20}, "")
    assert band == ("Calle A", 35) and back == 3
    res = c.calc([0], "C2", 1200)
    assert any("zona por acera" in n for n in res["notas"])


def test_vl_parcela_en_l_premios_sobre_frente_por_fondo():
    """4.3.8.2: L con 12 m de frente, 40 m de fondo y 24 m de ancho atrás (720 m2): a, b y c solo sobre 12 x 40 = 480 m2
    (2/3); d sobre todo el lote. R2: a 16% + c 15% = 31% x 2/3 + d 10% = 30,7%."""
    g = box(0, 10, 12, 50).union(box(12, 30, 24, 50))
    lot = {**_lot(12, 40), "g": g, "area": g.area}
    res = _vl([lot], {"Calle A": STREET_A}).calc([0], "R2", g.area)
    assert g.area == 720
    assert res["premio_art54"] == pytest.approx(0.31 * 2 / 3 + 0.10, abs=0.001)
    assert res["m2"] == round(170 * (1 + 0.31 * 2 / 3 + 0.10) * 30 / 10000 * 720)
    assert any("4.3.8.2" in n for n in res["notas"]) and any("4.3.8.2" in f for f in res["flags"])


def test_vl_parcela_regular_o_de_dos_calles_sin_recorte():
    """Rectángulo, forma casi regular (85% o más) o frente a dos calles (4.3.8.5): el premio sobre todo el lote."""
    c = _vl([_lot(15, 40)], {"Calle A": STREET_A})
    assert c._premium_share(15, 40, 600, {"A": 15}) == 1
    assert c._premium_share(15, 40, 680, {"A": 15}) == 1
    assert c._premium_share(15, 40, 1200, {"A": 15}) == 0.5
    assert c._premium_share(15, 40, 1200, {"A": 15, "B": 15}) == 1
    assert _calc([_lot(15, 40)], {"Calle A": STREET_A})._premium_share(15, 40, 1200, {"A": 15}) == 1


def test_vl_fos_no_sube_con_los_premios():
    """4.3.2: el FOS no pasa el máximo de la zona ni con premios: la huella queda en 60% del lote."""
    for w, depth, zone in ((15, 40, "R2"), (20, 30, "C2"), (30, 40, "C3"), (30, 30, "C3"), (20, 40, "C5")):
        res = _vl([_lot(w, depth)], {"Calle A": STREET_A}).calc([0], zone, w * depth)
        assert res["huella_m2"] <= 0.6 * w * depth + 1
