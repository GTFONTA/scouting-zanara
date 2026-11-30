"""Vicente López, Fase 0 (26/11/2026): UrbaSIG 12-2020 over the C.O.U. (municipios/vicente_lopez/GUIA_NORMATIVA.md)."""

from src.config import load_config
from tests import harness
from tests.test_municipios import _normativa, _point_in_zone, _zonaprop_items

VL = _normativa("vicente_lopez")


def _vl_row(monkeypatch, tmp_path, lat, lon, s, price):
    harness.offline(monkeypatch, tmp_path)
    from src import main
    cfg = load_config("vicente_lopez")
    cfg["productos"]["catastro"]["max_consultas_por_corrida"] = 0
    items = _zonaprop_items([(lat, lon, s, price)])
    items[0]["descriptionNormalized"] = ""
    return main.process({"zonaprop": items}, cfg, [], [])[0][0]


def test_overlay_and_not_in_the_agenda():
    cfg = load_config("vicente_lopez")
    assert cfg["municipio"]["en_prueba"] and cfg["productos"]["normativa_csv"].startswith("municipios/vicente_lopez/")
    assert all("vicente-lopez" in u for u in cfg["portales"]["zonaprop"]["start_urls"])
    k = cfg["agenda"]
    assert "vicente_lopez" not in k["primera_descarga"] and "vicente_lopez" not in k["rotacion"]   # Gonzalo decides


def test_zone_rules_of_the_cou():
    """R1 single-family (7.2.1.2), R2 multifamiliar (7.2.2.2), I1 houses, offices and state land without housing."""
    assert VL["R1"]["multifamiliar"] == "No" and VL["R1"]["subdiv_sup_min"] == "400"
    assert VL["R2"]["multifamiliar"] == "Sí" and VL["R2"]["densidad_neta"] == "170"
    assert VL["I1"]["multifamiliar"] == "No" and VL["I1"]["regla_unidades"] == "Unifamiliar por parcela"
    for z in ("T4", "CC", "DD", "FC1", "RES1", "UE"):
        assert VL[z]["regla_unidades"] == "Sin vivienda como producto"


def test_density_caps_a_tower_zone(monkeypatch, tmp_path):
    """T1: FOT 2,5 with 800 hab/ha -> 800 x 30 / 10.000 = 2,4 usable."""
    r = _vl_row(monkeypatch, tmp_path, *_point_in_zone("vicente_lopez", "T1"), 2000, 1200000)
    assert r["zona_fot_usado"] == "T1" and r["fot_usado"] == 2.5 and r["fot_efectivo"] == 2.4
