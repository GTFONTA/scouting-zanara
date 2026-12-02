"""Mapa de oportunidades a mano (la corrida semanal ya lo genera al final; ver src/mapa.py).

Usage:
    python tools/mapa_oportunidades.py                      # última corrida semanal (runs/AAAA-MM-DD_HHMM)
    python tools/mapa_oportunidades.py runs/2026-11-30_1030
    python tools/mapa_oportunidades.py runs/2026-11-30_1030 --copiar    # además, la copia fechada de mapa.copiar_a
    python tools/mapa_oportunidades.py --municipio tigre    # Tigre (o san_fernando): última de runs/tigre/
    python tools/mapa_oportunidades.py --municipio caba     # CABA (src/mapa_caba.py): última de runs/caba/
    python tools/mapa_oportunidades.py --municipio caba runs/caba/2026-11-27_0400
Output: runs/<corrida>/Mapa de oportunidades - <Municipio>.html
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src import mapa, mapa_caba  # noqa: E402
from src.config import load_config  # noqa: E402


def main() -> None:
    argv = sys.argv[1:]
    municipio = None
    if "--municipio" in argv:
        j = argv.index("--municipio")
        municipio = argv[j + 1]
        del argv[j:j + 2]
    args = [a for a in argv if not a.startswith("--")]
    cfg = load_config(municipio)
    mod = mapa_caba if cfg["municipio"].get("motor") == "caba" else mapa
    run = Path(args[0]) if args else (mod.latest_run() if mod is mapa_caba else mapa.latest_run(cfg["municipio"]["slug"]))
    if run is None:
        sys.exit("no hay corridas con resultado.csv")
    if not run.is_absolute():
        run = (ROOT / run).resolve()
    out = mod.build(run, cfg)
    if "--copiar" in argv and mod is mapa:
        print(f"copia -> {mapa.copy_out(out, run, cfg)}")


if __name__ == "__main__":
    main()
