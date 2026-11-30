"""Mapa de oportunidades (src/mapa.py): which municipios get it and the dated copies in mapa.copiar_a."""

from src import mapa


def test_enabled_only_for_listed_municipios():
    cfg = {"mapa": {"activo": True, "municipios": ["san_isidro"]}}
    assert mapa.enabled({**cfg, "municipio": {"slug": "san_isidro"}})
    assert not mapa.enabled({**cfg, "municipio": {"slug": "tigre"}})
    assert not mapa.enabled({"mapa": {"activo": False, "municipios": ["san_isidro"]}, "municipio": {"slug": "san_isidro"}})


def test_copy_keeps_newest_dated_copies_and_nothing_else(tmp_path):
    dest = tmp_path / "mapas"
    dest.mkdir()
    for d in ("2026-10-05", "2026-10-12", "2026-10-19"):
        (dest / f"Mapa de oportunidades - San Isidro - {d}.html").write_text("viejo")
    (dest / "otro archivo.html").write_text("no tocar")
    run = tmp_path / "2026-11-30_1030"
    run.mkdir()
    out = run / "Mapa de oportunidades - San Isidro.html"
    out.write_text("nuevo")
    cfg = {"mapa": {"copiar_a": str(dest), "copias_a_conservar": 2}}
    copy = mapa.copy_out(out, run, cfg)
    assert copy.name == "Mapa de oportunidades - San Isidro - 2026-11-30.html" and copy.read_text() == "nuevo"
    assert sorted(p.name for p in dest.iterdir()) == [
        "Mapa de oportunidades - San Isidro - 2026-10-19.html",
        "Mapa de oportunidades - San Isidro - 2026-11-30.html",
        "otro archivo.html"]


def test_no_copy_without_destination(tmp_path):
    out = tmp_path / "m.html"
    out.write_text("x")
    assert mapa.copy_out(out, tmp_path, {"mapa": {}}) is None
