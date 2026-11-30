"""Mapa de oportunidades a mano (la corrida semanal ya lo genera al final; ver src/mapa.py).

Usage:
    python tools/mapa_oportunidades.py                      # última corrida semanal (runs/AAAA-MM-DD_HHMM)
    python tools/mapa_oportunidades.py runs/2026-11-30_1030
    python tools/mapa_oportunidades.py runs/2026-11-30_1030 --copiar    # además, la copia fechada de mapa.copiar_a
Output: runs/<corrida>/Mapa de oportunidades - <Municipio>.html
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src import mapa  # noqa: E402
from src.config import load_config  # noqa: E402


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    run = Path(args[0]) if args else mapa.latest_run()
    if run is None:
        sys.exit("no hay corridas con resultado.csv en runs/")
    if not run.is_absolute():
        run = (ROOT / run).resolve()
    cfg = load_config()
    out = mapa.build(run, cfg)
    if "--copiar" in sys.argv:
        print(f"copia -> {mapa.copy_out(out, run, cfg)}")


if __name__ == "__main__":
    main()
