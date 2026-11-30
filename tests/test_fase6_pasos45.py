"""Fase 6, pasos 4 y 5 y parcela mínima por radio: ranking por producto, englobamiento, premio de Ra (sin red)."""

from shapely.geometry import LineString, box

from src.calculadora import Calculadora, parcelamiento_rules


def _cca(circ: int, secc: str, manzana: int, parcela: int = 1) -> str:
    return f"097{circ:02d}0{secc}" + "0" * 14 + "0" * 7 + f"{manzana:04d}000" + f"{parcela:04d}000"


class Toy:
    """Two 10 x 30 m lots side by side on 'Calle', street axis at y = 0, line municipal at y = 10."""

    def __init__(self, ccas=None):
        ccas = ccas or [f"A{i}" for i in range(2)]
        self.parcels = [{"cca": ccas[i], "pda": f"P{i}", "g": box(10 * i, 10, 10 * i + 10, 40), "area": 300.0,
                         "frentes": {"Calle": 10.0}} for i in range(2)]
        self.name_geom = {"Calle": LineString([(-100, 0), (200, 0)])}

    def zone_of(self, g):
        return [("Rma5", 1.0)]

    def neighbors(self, i):
        return {1 - i}


def test_ra_unification_premium():
    """Art. 1.2.1.3: the first lot is the base, +10% of FOT per lot added, at most +20% (Gonzalo, 29/11/2026);
    Ra1 tower up to 41 m with 6 m side setbacks."""
    alt = {"nombre": "torre", "fot": 2.2, "altura": 25, "laterales": 5,
           "unificacion": {"fot_por_lote": 0.1, "fot_max": 0.2, "altura": 41, "laterales": 6, "art": "1.2.1.3"}}
    assert Calculadora._unified(alt, 1) is None
    two, three, four = (Calculadora._unified(alt, n) for n in (2, 3, 4))
    assert two["fot"] == 2.42 and two["altura"] == 41 and two["laterales"] == 6
    assert three["fot"] == 2.64 and four["fot"] == 2.64
    assert "unificación de 2 lotes" in two["nombre"] and two["unificacion"] is None


def test_surface_is_covered():
    """Duda 2 (Gonzalo, 29/11/2026): a listing whose surface is the covered area takes the pin's parcel as the lot."""
    from src.normalize import surface_is_covered
    assert surface_is_covered({"superficie_cubierta_m2": 618, "titulo": "Casa", "descripcion": ""}, 618)
    assert surface_is_covered({"titulo": "Casa", "descripcion": "Hermosa casa de 450 m2 cubiertos"}, 450)
    assert not surface_is_covered({"superficie_cubierta_m2": 250, "titulo": "Casa", "descripcion": ""}, 618)
    # the text also states it as the lot: it is the lot
    assert not surface_is_covered({"superficie_cubierta_m2": 450, "titulo": "Casa", "descripcion": "Lote de 450 m2"}, 450)


def test_parcelamiento_by_radio_manzana_and_street():
    rules = parcelamiento_rules("san_isidro")
    assert {"Rm1", "Rb1", "Cm1", "Cmb3"} <= set(rules)
    c = Calculadora(Toy([_cca(2, "B", 104), _cca(5, "C", 1)]), "san_isidro")
    c.radios = [("Rb1", "1", box(-50, 0, 50, 60)), ("Rm1", "9", box(-50, 0, 50, 60)), ("Cm1", "2", box(-50, 0, 50, 60))]
    rb1 = c.parcelamiento([1], "Rb1")
    assert rb1["sup"] == 1000 and rb1["ancho"] == 25 and "radio 1" in rb1["nota"]
    rm1 = c.parcelamiento([0], "Rm1")              # II-B manzana 104: 20 m and 800 m2 by manzana, whatever the radio
    assert rm1["sup"] == 800 and rm1["ancho"] == 20
    assert c.parcelamiento([1], "Rm1") is None     # radio 9, another manzana: the general minimum
    assert c.parcelamiento([1], "Cm1") is None     # Guayaquil / Godoy Cruz only for lots on those streets
    c.padron.parcels[1]["frentes"] = {"Guayaquil": 10.0}
    cm1 = c.parcelamiento([1], "Cm1")
    assert not cm1.get("sup") and any("Guayaquil" in a for a in cm1["avisos"])


def test_englobamiento_unlocks_rma5_minimum_lot():
    """Rma5: FOT 1,8 only with a 15 m / 400 m2 lot. Two 10 x 30 lots give 450 m2 each; joined, 1.080 m2."""
    from src.englobamiento import Englobador
    pad = Toy()
    calc = Calculadora(pad, "san_isidro")
    eng = Englobador(pad, calc, {"Rma5": [{"zona": "Rma5"}]}, {"englobamiento": {"ganancia_min_m2": 100}})
    res = eng.gain([0], [1], "")
    assert (res["m2_a"], res["m2_b"], res["m2"]) == (450, 450, 1080) and res["ganancia"] == 180
    row = {"id": "x", "resultado": "oportunidad", "ubicacion_catastral": "confirmada", "_idx": [0],
           "precio_usd": 300000, "localidad": "", "direccion": "Calle 100"}
    assert eng.neighbours([row]) == 1
    assert row["englobamiento_tipo"] == "lindero" and row["englobamiento_con"] == "P1"
    assert row["englobamiento_incidencia_usd_m2"] == round(600000 / 1080)     # the neighbour at the same USD/m2
    eng.ph = {1: "aviso de PH o departamento en la parcela"}                   # never a PH neighbour
    row2 = {**row, "englobamiento_tipo": None}
    assert eng.neighbours([row2]) == 0


def test_ranking_figures_per_product():
    from src.config import load_config
    from src.ranking import apply
    cfg = load_config()
    base = {"zonas_candidatas": "Rma1", "localidad": "San Isidro", "ubicacion_catastral": "confirmada",
            "mediana_usd_m2_lote": 1000, "comparables": "San Isidro 1000 USD/m2 (40 lotes)", "zona_unidades": "Rmb1"}
    flats = {**base, "id": "a", "precio_usd": 600000, "superficie_m2": 1000, "m2_construibles": 1500,
             "multifamiliar_estado": "Sí", "zona_fot_usado": "Rma1"}
    lots = {**base, "id": "b", "precio_usd": 400000, "superficie_m2": 2000, "m2_construibles": 1000,
            "multifamiliar_estado": "No", "lotes_frente_propio": 5, "agrupadas_calle": 4}
    small = {**base, "id": "c", "precio_usd": 100000, "superficie_m2": 400, "m2_construibles": 480,
             "multifamiliar_estado": "Sí", "lotes_frente_propio": 1}
    loose = {**lots, "id": "d", "ubicacion_catastral": "ambigua"}
    cond = {**flats, "id": "e", "multifamiliar_estado": "Condicional"}
    out = apply([flats, lots, small, loose, cond], cfg)
    assert [r["id"] for r in out["multifamiliar_condicional"]] == ["e"]          # not by right: its own list
    assert [r["id"] for r in out["multifamiliar"]] == ["a"] and flats["rk_multifamiliar_incidencia"] == 400
    assert flats["rk_multifamiliar_indicador"] == flats["rk_multifamiliar_venta"] - 400
    assert [r["id"] for r in out["lotes"]] == ["b"] and lots["rk_lotes_incidencia"] == 200
    assert lots["rk_lotes_indicador"] == 800 and [r["id"] for r in out["casas"]] == ["b"]
    assert small["ranking"] is None                                  # below every size minimum
    assert [r["id"] for r in out["revisar"]] == ["d"] and loose["ranking"].startswith("revisar a mano")
