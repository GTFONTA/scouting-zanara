"""Fase 6, paso 1: lectura de direcciones para emparejar el aviso con su parcela (sin red ni padrón)."""

from src.padron import georef_query, parse_address


def test_parse_address():
    assert parse_address("Avenida Centenario al 2000") == (["Avenida Centenario"], 2000)
    assert parse_address("Verduga  al 1700 Entre Los Platanos y Los Paraisos") == (["Verduga"], 1700)
    assert parse_address("J.m.castillo 854\\u002F 64") == (["J.m.castillo"], 854)
    assert parse_address("Juan Bautista De Lasalle 2641, B1643cvy Beccar, Provincia De Buenos Aires") == \
        (["Juan Bautista De Lasalle"], 2641)
    assert parse_address("Fleming y Paraná") == (["Fleming", "Paraná"], None)
    assert parse_address("Barrio Parque Aguirre") == (["Barrio Parque Aguirre"], None)


def test_georef_query_drops_noise_words():
    assert georef_query({"direccion": "Avenida Centenario al 2000"}) == "centenario 2000"
    assert georef_query({"direccion": "Intendente Neyer 2770"}) == "neyer 2770"
    assert georef_query({"direccion": "Barrio Parque Aguirre"}) is None


def test_generic_pins_need_three_different_streets():
    from src.padron import generic_pins
    pin = {"lat": -34.49489, "lon": -58.54642}
    office = [{**pin, "direccion": d} for d in ("Tomkinson al 3700", "Mosconi al 2700", "Rodo al 1300")]
    assert generic_pins(office) == {(-34.49489, -58.54642)}
    corner = [{**pin, "direccion": d} for d in ("Juncal 200", "Carlos Pellegrini 900", "Juncal al 200")]
    typo = [{**pin, "direccion": d} for d in ("Vélez Sarsfield al 1951", "Velez Sarfield al 1951", "Velez Sarsfield 1900")]
    assert generic_pins(corner) == set() and generic_pins(typo) == set()


def test_generic_pins_count_real_addresses_in_san_isidro():
    """21/12/2026: Reclus al 800, published by several agencies with the address written differently, was taken as a
    generic pin and got the localidad's highest FOT (3.0 instead of 0.8): 3 false opportunities."""
    from src.config import load_config
    from src.locate import mark_generic_pins
    pin = {"lat": -34.49093, "lon": -58.56205}

    def marked(rows, slug=None):
        rows = [{**pin, "direccion": d, "barrio": b} for d, b in rows]
        return mark_generic_pins(rows, load_config(slug)["zonificacion"])

    same_lot = [("Reclus al 800", "La Horqueta"), ("RECLUS 800", "Beccar"), ("Reclus N° 800", "San Isidro"),
                ("Casa Zona Newman, Reclus al 800", "La Horqueta")]
    default_pin = [("Acceso Norte - Colectora Par al 600", "La Horqueta"), ("Av La Alameda 0", "La Alameda 2"),
                   ("Barrio Privado Camino Real", "Camino Real"), ("3 De Febrero 2383", "San Isidro")]
    assert marked(same_lot) == 0 and marked(default_pin) == 4
    assert marked(same_lot, "tigre") == marked(same_lot, "san_fernando") == marked(same_lot, "vicente_lopez") == 4


def test_generic_pin_takes_the_location_of_another_publication():
    """21/12/2026: Mosconi al 2700 on the agency's pin got FOT 3.0; the same lots, at other prices, are in Rb3 (0.8)."""
    from src.locate import republished_at
    base = {"motivo_descarte": "", "superficie_m2": 1115, "direccion": "General Mosconi al 2700"}
    lost = {**base, "id": "lost", "direccion": "Mosconi  al 2700", "pin_generico": True, "ubicacion_catastral": "ambigua"}
    known = {**base, "id": "known", "ubicacion_catastral": "confirmada", "flag_confianza": "exacta", "lat_usada": -34.47,
             "lon_usada": -58.55}
    found = lambda *rows, **k: [(r["id"], t["id"]) for r, t in republished_at(list(rows), k.get("confirmed", True))]
    assert found(lost, known) == [("lost", "known")]
    closer = {**known, "id": "closer"}
    assert found(lost, {**known, "superficie_m2": 1109}, closer) == [("lost", "closer")]
    for other in ({"superficie_m2": 2224}, {"direccion": "Mosconi al 3100"}, {"direccion": "Reclus al 2700"},
                  {"direccion": "Mosconi"}, {"pin_generico": True}, {"ubicacion_catastral": "ambigua"}):
        assert found(lost, {**known, **other}) == []
    assert found({**lost, "pin_generico": False}, known) == []                   # its own pin is good
    assert found(lost, {**known, "ubicacion_catastral": None}, confirmed=False) == [("lost", "known")]    # no padrón


def test_apply_parcel_zone_from_the_parcel():
    from src.padron import apply_parcel
    fot = {"Rm1": 1.2, "Cma1": 1.8, "Rb1": 1.0}.get
    m = {"estado": "confirmada", "candidatas": 1, "partidas": ["097006435"], "superficie_catastro": 871,
         "zonas_parcela": [("Rm1", 0.75), ("Cma1", 0.18)], "lat_catastro": -34.488, "lon_catastro": -58.505}
    r = {"zona_fot_usado": "Cma1", "zonas_candidatas": "Cma1,Rm1"}
    assert apply_parcel(r, m, fot, 0.2)
    assert r["zonas_candidatas"] == "Rm1" and r["zona_fot_usado"] == "Rm1" and r["fot_fuente"] == "parcela"
    r = {}
    m2 = {**m, "zonas_parcela": [("Rb1", 0.46), ("Rm1", 0.46)]}
    apply_parcel(r, m2, fot, 0.2)
    assert r["zonas_candidatas"] == "Rb1,Rm1" and r["zona_fot_usado"] == "Rm1"       # the most favorable of the two
    r = {}
    assert not apply_parcel(r, {"estado": "ambigua", "candidatas": 4, "street_view_candidatas": ["u1", "u2"]}, fot, 0.2)
    assert r["ubicacion_catastral"] == "ambigua" and r["street_view_candidatas"] == "u1 u2"


def test_apply_parcel_keeps_each_zone_share():
    from src.padron import apply_parcel
    fot = {"Rm1": 1.2, "Cma1": 1.8, "Rb1": 1.0}.get
    m = {"estado": "confirmada", "candidatas": 1, "partidas": ["097006435"], "superficie_catastro": 871,
         "zonas_parcela": [("Rm1", 0.60), ("Rb1", 0.30), ("Cma1", 0.10)], "lat_catastro": -34.488, "lon_catastro": -58.505}
    r = {}
    apply_parcel(r, m, fot, 0.2)
    assert r["cuotas_zona"] == "Rm1:0.667,Rb1:0.333"       # the 10% sliver goes to the others (drawing error)
    r = {}
    apply_parcel(r, {**m, "zonas_parcela": [("Rm1", 0.95)]}, fot, 0.2)
    assert "cuotas_zona" not in r


def test_two_zone_parcel_prorates_the_fot():
    """C.O.U. 1.1.2.3 / 1.2.2.7 D: multifamiliar only on the part of the zone that allows it, never the best zone."""
    from src import evaluate
    from src.evaluate import zone_shares, _per_zone, _prorate_units
    assert zone_shares({"cuotas_zona": "Rm1:0.750,Cma1:0.250"}) == {"Rm1": 0.75, "Cma1": 0.25}
    assert zone_shares({"cuotas_zona": "Rm1:1.000"}) == {}
    u_a = dict.fromkeys(evaluate.PRODUCTS)
    u_a.update(multifamiliar_unidades=20, lotes_frente_propio=6)
    u_b = dict.fromkeys(evaluate.PRODUCTS)
    u_b.update(lotes_frente_propio=3)
    shares = {"A": 0.7, "B": 0.3}
    best = _per_zone([({"zona": "A"}, u_a), ({"zona": "B"}, u_b)], shares, lambda t: t[1]["lotes_frente_propio"])
    u = _prorate_units(best, shares)
    assert u["multifamiliar_unidades"] == 14 and u["lotes_frente_propio"] == 4 + 0   # floor(6*.7) + floor(3*.3)
    assert u["lotes_calle_interna"] is None


def test_calculadora_envelope_and_conditions():
    """A 20 x 40 m lot mid-block (block 100 m deep) on a street, in a toy padrón: FOT, envelope and street conditions."""
    from shapely.geometry import LineString, box
    from src.calculadora import Calculadora

    class Toy:
        def __init__(self):
            lot = box(0, 10, 20, 50)                       # street axis at y = 0, line municipal at y = 10
            others = [box(x, 10, x + 20, 50) for x in (-40, -20, 20, 40)] + [box(x, 60, x + 20, 110) for x in (-20, 0, 20)]
            self.parcels = [{"cca": "M1", "g": lot, "frentes": {"Ader": 20.0}}] + \
                [{"cca": "M1", "g": g, "frentes": {}} for g in others]
            self.name_geom = {"Ader": LineString([(-100, 0), (200, 0)])}

    c = Calculadora(Toy(), "san_isidro")
    # Rma2: FOT 1.8, 3 levels, pulmón E = 0,35 x 100 m = 35 m from the line municipal, front setback 3 m
    r = c.calc([0], "Rma2", 800, "San Isidro")
    assert r["permitido"] and r["huella_m2"] == 480 and r["m2"] == 1440 and r["tope"] == "FOT"
    # Cma3 on Av. Ader: multifamiliar needs more than 17 m on Ader: 20 m is enough
    r = c.calc([0], "Cma3", 800, "Boulogne")
    assert r["permitido"] and r["alternativa"].startswith("radio 3")
    # Rma4: FOS 0,25 x 3 levels = 0,75 < FOT 1: the envelope (FOS) rules
    r = c.calc([0], "Rma4", 800, "Beccar")
    assert r["fot_efectivo"] < 1.0
    assert c.calc([0], "Rb1", 800, "") is None
    # toy coordinates are outside the zoning map: no radio, the radio condition passes and asks to check it
    r = c.calc([0], "Cma3", 800, "Boulogne")
    assert r["radio"] == "" and any("radio" in f for f in r["flags"])


def test_calculadora_levels_radios_and_anexo():
    """2,80 m per floor, planta baja libre, radio conditions and the Anexo VI block keys."""
    from src.calculadora import Calculadora, _anexo_key, _block_key, anexo_pulmones, map_label

    c = Calculadora(None, "san_isidro")
    assert c.levels({"altura": 9.5}) == 3 and c.levels({"altura": 11.5}) == 4
    assert c.levels({"altura": 20}) == 7 and c.levels({"altura": 27.5}) == 9
    assert c.levels({"altura": 25, "pb_libre": True}) == 7 and c.levels({"niveles_hoja": 3, "altura": 11}) == 3
    ok, _ = c._meets({"radio": [4, 6]}, 20, 500, [], "", "6")
    no, why = c._meets({"radio": [4, 6]}, 20, 500, [], "", "1")
    assert ok and not no and "radio 1" in why
    assert not c._meets({"no_radio": [1, 2, 6, 7]}, 30, 900, [], "", "7")[0]
    assert c._meets({"radio": ["9a"]}, 20, 500, [], "", "9a")[0]
    assert map_label("Ca1-AC") == "Ca1C" and map_label("APP/2") == "APP2" and map_label("CR1-A") == "CR1"
    assert _anexo_key("VIII-D", "88a") == ("08", "0D", "008800A")
    assert _anexo_key("II-C", "fraccion 1") == ("02", "0C", "F0001000")
    assert _block_key("097010B0000000000000000000000046000000100A") == ("01", "0B", "0046000")
    a = anexo_pulmones("san_isidro")
    assert a[("01", "0B", "0046000")].startswith("Índice 7") and a[("01", "0B", "0083000")] == "sin pulmón"


def test_anexo6_sheet_reading():
    """Boletín 1034: shifted font codes, parcel numbers -> ARBA parcela, block keys of the title box."""
    from tools.fase6_anexo6 import block_keys, dec, label_parcel, text_state
    assert dec("'5%#.#\x03\x13\x1c\x13\x12\x12\x12") == "ESCALA 1:1000"
    assert dec("2WNOP") == "Pulmón"        # the text layer drops the 'ó': the word is put back
    assert label_parcel("4b") == "000400B" and label_parcel("12") == "0012000" and label_parcel("12.44") is None
    assert block_keys("VIII", "E", "179 y Fr.I") == [("08", "0E", "0179000"), ("08", "0E", "F0001000")]
    assert text_state("Por la particularidad ... no corresponde fijar el trazado de Pulmón de Manzana.") == "sin_pulmon"
    assert text_state("No le corresponde fijar trazado ... deberán dejar un Fondo Libre = 3,00m por todo") == "fondo_libre_3"
    assert text_state("Trazado del Pulmón según Fórmula E= 0,35xA") == "formula"


def test_calculadora_drawn_pulmon():
    """The drawn pulmón is taken off the lot; what is left behind it doesn't count; a lot it doesn't touch, or a
    front it reaches open, keeps the fondo libre."""
    from shapely.geometry import LineString, box
    from src.calculadora import Calculadora, _block_key

    class Toy:
        def __init__(self):
            lot = box(0, 10, 20, 50)                       # street axis at y = 0, line municipal at y = 10
            self.parcels = [{"cca": "M1", "g": lot, "frentes": {"Ader": 20.0}}] + \
                [{"cca": "M1", "g": box(x, 10, x + 20, 50), "frentes": {}} for x in (-40, -20, 20, 40)]
            self.name_geom = {"Ader": LineString([(-100, 0), (200, 0)])}

    c = Calculadora(Toy(), "san_isidro")
    sheet = {"clave": "X 1", "pagina_pdf": 9, "estado": "dibujo", "notas": "", "etiquetas_en_su_parcela": 1.0}
    key = _block_key("M1")
    # Rma2: retiro de frente 3 m, so the band starts at y = 13; the pulmón from y = 25: 12 m x 20 m
    c.sheets = {key: {**sheet, "g": box(-50, 25, 100, 70)}}
    r = c.calc([0], "Rma2", 800, "San Isidro")
    assert r["huella_m2"] == 240 and r["lamina_anexo"] == "X 1 (dibujo)"
    # a pulmón strip from y = 25 to 35: the part behind it (y 35 to 47) is cut off from the street
    c.sheets = {key: {**sheet, "g": box(-50, 25, 100, 35)}}
    assert c.calc([0], "Rma2", 800, "San Isidro")["huella_m2"] == 240
    # the pulmón doesn't touch the lot: fondo libre
    c.sheets = {key: {**sheet, "g": box(-50, 60, 100, 70)}}
    assert any("no toca" in n for n in c.calc([0], "Rma2", 800, "San Isidro")["notas"])
    # the pulmón reaches the street front: open side, fondo libre
    c.sheets = {key: {**sheet, "g": box(5, 10, 15, 70)}}
    assert any("abierto" in n for n in c.calc([0], "Rma2", 800, "San Isidro")["notas"])
    # the sheet says there is no pulmón
    c.sheets = {key: {**sheet, "estado": "sin_pulmon", "g": None}}
    assert any("sin pulmón" in n for n in c.calc([0], "Rma2", 800, "San Isidro")["notas"])
