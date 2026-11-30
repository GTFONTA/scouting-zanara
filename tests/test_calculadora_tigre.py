"""Calculadora por parcela de Tigre (src/calculadora_tigre.py): art. 54 y Ord. 4448 art. 12 k sobre lotes de juguete."""

import math

import pytest
from shapely.geometry import LineString, box

from src.calculadora_tigre import CalculadoraTigre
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


def _calc(parcels, streets, pb=None, kinds=None, gradient=None):
    cfg = load_config("tigre")
    c = CalculadoraTigre(_Padron(parcels, streets), cfg)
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
