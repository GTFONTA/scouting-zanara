"""Automatic runs while the PC is on (Gonzalo, 24/11/2026): the rules of src/agenda.py."""

import json
from datetime import datetime

from src.agenda import Run, decide, pending
from src.config import load_config

K = load_config()["agenda"]
TUE = datetime(2026, 12, 1, 11, 0)            # a Tuesday; that week's San Isidro ran on Monday 30/11
SI_DONE = Run("san_isidro", datetime(2026, 11, 30, 10, 30), True)
LEFT = ["zonaprop: primera descarga en curso: 1 búsqueda(s) sin terminar"]
ML_LEFT = ["mercadolibre: fichas pendientes: 300 quedan para la próxima corrida"]
ML_BLOCKED = ["mercadolibre: falla"]


def test_caba_first_until_its_first_download_is_done():
    m, why = decide(TUE, [SI_DONE, Run("caba", datetime(2026, 11, 25, 3, 0), True, LEFT)], K)
    assert m == "caba" and "primera descarga en curso" in why
    done = Run("caba", datetime(2026, 11, 25, 3, 0), True, [])
    assert decide(TUE, [SI_DONE, done], K)[0] == "tigre"                      # never ran
    tigre = Run("tigre", datetime(2026, 11, 26, 11, 0), True, [])
    assert decide(TUE, [SI_DONE, done, tigre], K)[0] == "san_fernando"


def test_second_batch_the_same_day_four_hours_apart():
    morning = Run("caba", TUE.replace(hour=10), True, LEFT)
    assert decide(TUE.replace(hour=13), [SI_DONE, morning], K)[0] is None       # 3 h later
    m, why = decide(TUE.replace(hour=14), [SI_DONE, morning], K)
    assert m == "caba" and "2 de 2" in why
    later = Run("caba", TUE.replace(hour=14), True, LEFT)
    assert decide(TUE.replace(hour=19), [SI_DONE, morning, later], K) == (None, "hoy ya corrió caba")


def test_one_municipio_per_day_and_never_two_at_once():
    tigre_today = Run("tigre", TUE.replace(hour=9), True, [])
    assert decide(TUE, [SI_DONE, tigre_today], K) == (None, "hoy ya corrió tigre")
    going = Run("caba", TUE.replace(hour=10, minute=30), False)
    assert "en curso" in decide(TUE, [SI_DONE, going], K)[1]


def test_san_isidro_goes_first():
    monday = datetime(2026, 11, 30, 9, 0)
    assert decide(monday, [], K)[0] is None                                     # before 10:30
    assert decide(monday.replace(hour=12), [], K) == (None, "esperando la corrida semanal de San Isidro")
    assert decide(monday.replace(hour=12), [SI_DONE], K) == (None, "hoy ya corrió san_isidro")
    # San Isidro's task didn't start for 2 days: the queue goes on anyway
    assert decide(datetime(2026, 12, 2, 12, 0), [], K)[0] == "caba"


def test_vicente_lopez_goes_last():
    """Gonzalo, 30/11/2026: Vicente López only after CABA (and Tigre and San Fernando) finish their first download."""
    three = [SI_DONE] + [Run(m, datetime(2026, 11, 28, 11, 0), True, []) for m in ("caba", "tigre")]
    assert decide(TUE, three, K)[0] == "san_fernando"
    four = three + [Run("san_fernando", datetime(2026, 11, 29, 11, 0), True, [])]
    assert decide(TUE, four, K)[0] == "vicente_lopez"


def test_weekly_rotation_once_everything_is_downloaded():
    done = [SI_DONE] + [Run(m, datetime(2026, 11, 28, 11, 0), True, [])
                        for m in ("caba", "tigre", "san_fernando", "vicente_lopez")]
    assert decide(TUE, done, K)[0] == "caba"                                    # Tuesday
    assert decide(datetime(2026, 12, 2, 11, 0), done, K)[0] == "tigre"          # Wednesday
    assert decide(datetime(2026, 12, 4, 11, 0), done, K)[0] == "vicente_lopez"  # Friday
    assert decide(datetime(2026, 12, 5, 11, 0), done, K)[0] is None             # Saturday: free


def test_a_municipio_that_only_fails_is_skipped():
    done = Run("caba", datetime(2026, 11, 25, 3, 0), True, [])
    broken = [Run("tigre", datetime(2026, 11, 26 + i, 11, 0), True, ["zonaprop: falla"]) for i in range(3)]
    assert decide(TUE, [SI_DONE, done] + broken, K)[0] == "san_fernando"


def test_pending_reads_what_the_run_left(tmp_path):
    (tmp_path / "salud_final.json").write_text(json.dumps([
        {"portal": "zonaprop", "falla": False, "errores": [],
         "avisos_menores": ["primera descarga en curso: 1 búsqueda(s) sin terminar"]},
        {"portal": "Ciudad 3D", "falla": False, "errores": ["tope de 3000 consultas por corrida: 12 consultas quedan "
                                                            "para la próxima corrida"]},
        {"portal": "mercadolibre", "falla": True, "errores": ["bloqueo abriendo fichas: x"], "avisos_menores": []}]),
        encoding="utf-8")
    finished, left = pending(tmp_path)
    assert finished and len(left) == 3 and left[-1] == "mercadolibre: falla"


def _all_done(**left):
    return [SI_DONE] + [Run(m, datetime(2026, 11, 28, 11, 0), True, left.get(m, []))
                        for m in ("caba", "tigre", "san_fernando", "vicente_lopez")]


def test_what_mercado_libre_left_does_not_hold_the_queue():
    """Gonzalo, 24/12/2026: Tigre, blocked by Mercado Libre, ran every day and nobody else did."""
    for left in (ML_LEFT, ML_BLOCKED):
        done = _all_done(tigre=left)
        assert decide(TUE, done, K)[0] == "caba"
        assert decide(datetime(2026, 12, 3, 11, 0), done, K)[0] == "san_fernando"
    both = _all_done(tigre=ML_BLOCKED + LEFT)                                   # Zonaprop unfinished: still first
    assert decide(TUE, both, K)[0] == "tigre"


def test_free_days_go_on_with_tigres_mercado_libre():
    sat = datetime(2026, 12, 5, 9, 0)
    done = _all_done(tigre=ML_LEFT, caba=ML_LEFT)                               # only the ones in the config
    m, why = decide(sat, done, K)
    assert m == "tigre" and "día libre" in why
    first = Run("tigre", sat, True, ML_LEFT)
    assert decide(sat.replace(hour=12), done + [first], K)[0] is None           # 3 h later
    assert decide(sat.replace(hour=13), done + [first], K)[0] == "tigre"
    blocked = Run("tigre", sat, True, ["mercadolibre: bloqueo abriendo fichas: x; quedan para la próxima corrida"])
    assert decide(sat.replace(hour=13), done + [blocked], K)[0] is None         # the block lasts for hours
    assert decide(sat, _all_done(), K)[0] is None                               # nothing left: free
