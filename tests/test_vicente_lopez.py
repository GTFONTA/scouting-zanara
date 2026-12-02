"""Vicente López: Fase 0 (26/11/2026) and the 8 decisions of Gonzalo (30/11/2026) over the C.O.U.
(municipios/vicente_lopez/GUIA_NORMATIVA.md, section 5)."""

from src.config import load_config
from src.evaluate import special_houses, u13_row, units
from tests import harness
from tests.test_municipios import _normativa, _point_in_zone, _zonaprop_items

VL = _normativa("vicente_lopez")
P = load_config("vicente_lopez")["productos"]


def _vl_row(monkeypatch, tmp_path, lat, lon, s, price, title="Lote prueba"):
    harness.offline(monkeypatch, tmp_path)
    from src import main
    cfg = load_config("vicente_lopez")
    cfg["productos"]["catastro"]["max_consultas_por_corrida"] = 0
    items = _zonaprop_items([(lat, lon, s, price)])
    items[0]["descriptionNormalized"] = ""
    items[0]["title"] = title
    return main.process({"zonaprop": items}, cfg, [], [])[0][0]


def test_overlay_and_agenda():
    """#1 thresholds as San Isidro; #2 last in the first download (after CABA, Tigre and San Fernando), Fridays."""
    cfg = load_config("vicente_lopez")
    assert cfg["municipio"]["en_prueba"] and cfg["criterio"]["incidencia_max_usd"] == 400
    assert all("vicente-lopez" in u for u in cfg["portales"]["zonaprop"]["start_urls"])
    assert not cfg["parcela"]["activo"] and not cfg["parcela"]["calculadora"]          # padrón only for San Isidro
    k = cfg["agenda"]
    assert k["primera_descarga"][-1] == "vicente_lopez" and k["primera_descarga"][0] == "caba"
    assert k["rotacion"][4] == "vicente_lopez"


def test_zone_rules_of_the_cou():
    """R1 single-family (7.2.1.2), R2 multifamiliar (7.2.2.2), I1 houses; offices and state land without housing.
    #5: C1 FOT 1,5 (UrbaSIG said 2,5), 1,8 with premios."""
    assert VL["R1"]["multifamiliar"] == "No" and VL["R2"]["multifamiliar"] == "Sí"
    assert VL["I1"]["regla_unidades"] == "Unifamiliar por parcela"
    for z in ("T4", "CC", "DD", "FC1", "RES1", "UE"):
        assert VL[z]["regla_unidades"] == "Sin vivienda como producto"
    assert (VL["C1A"]["fot"], VL["C1A"]["fot_max"], VL["C1A"]["densidad_neta"]) == ("1.5", "1.8", "300")
    assert VL["Rm1"]["fot_max"] == "" and VL["R1"]["fot_max"] == ""                    # premios not reviewed


def test_r2_vivienda_multifamiliar_especial():
    """#3 (4.3.4.14, 4.3.7.1): 3 houses on the first 240 m2 + 170 hab/ha x 1,25 on the rest / 4, up to 10, on lots of
    15 x 40 or more."""
    spec = VL["R2"]["casas_especiales"]
    assert special_houses(spec, 170, 600, 15, P) == 4
    assert special_houses(spec, 170, 1000, 20, P) == 7
    assert special_houses(spec, 170, 3000, 30, P) == 10
    assert special_houses(spec, 170, 600, 12, P) is None                    # under 15 m of front
    u = units(VL["R2"], 1000, 20, P)
    assert u["agrupadas_calle"] == 7 and u["unidades_por_derecho"] == 7 and round(u["m2_por_casa"]) == 143


def test_premios_with_density_and_the_density_cap(monkeypatch, tmp_path):
    """#4: T1 on 2 minimum lots (1.800 m2): FOT 2,5 x 1,25 = 3,125, density 800 x 1,25 = 1.000 -> 3,0 usable.
    #8: more than 15 units asks for AySA's factibilidad."""
    lat, lon = _point_in_zone("vicente_lopez", "T1")
    r = _vl_row(monkeypatch, tmp_path, lat, lon, 2000, 1200000)
    assert r["zona_fot_usado"] == "T1" and r["fot_usado"] == 3.125 and r["fot_efectivo"] == 3.0
    assert "premio_ley_8912_aplicado" in r["flags"] and "factibilidad_cloacal_4312" in r["flags"]
    small = _vl_row(monkeypatch, tmp_path, lat, lon, 1000, 600000)
    assert small["fot_usado"] == 2.5 and small["fot_efectivo"] == 2.4                # 800 x 30 / 10.000


def test_u14_only_for_sheds(monkeypatch, tmp_path):
    """#6 (7.11.14): a shed in R2 is valued with FOT 1,2 and 300 hab/ha (x1,25 with premios on 2 lots of 30 x 900);
    the density tops it at 375 x 30 / 10.000 = 1,125. A plain lot stays R2."""
    lat, lon = _point_in_zone("vicente_lopez", "R2")
    shed = _vl_row(monkeypatch, tmp_path, lat, lon, 1900, 500000, "Galpón en venta")
    assert shed["zona_fot_usado"] == "R2 U14" and shed["fot_usado"] == 1.5 and shed["fot_efectivo"] == 1.12
    small = _vl_row(monkeypatch, tmp_path, lat, lon, 1500, 500000, "Galpón en venta")
    assert small["zona_fot_usado"] == "R2 U14" and small["fot_usado"] == 1.2
    assert "u14_reconversion_galpon" in shed["flags"]
    lot = _vl_row(monkeypatch, tmp_path, lat, lon, 1500, 500000)
    assert lot["zona_fot_usado"] != "R2 U14" and "u14_reconversion_galpon" not in lot["flags"]


def test_u13_formula():
    """#7 (7.11.13): 7.500 m2 of I1 -> FOT 1,45 and 512,5 hab/ha on the net lot (cesión 10,25%)."""
    row = VL["I1 U13"]
    y = u13_row(row, 7500, P)
    assert round(float(y["fot"]), 2) == 1.30 and y["densidad_neta"] == "460"
    assert u13_row(row, 4000, P) is None and u13_row(row, 11000, P) is None
    assert u13_row(row, 4700, P) is not None                                 # 7% tolerance under 5.000
