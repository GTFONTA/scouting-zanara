"""Remates judiciales del Boletín Oficial de la Provincia (src/remates.py) a mano.

Usage:
    python tools/remates_boletin.py                 # lee las secciones nuevas del Boletín (la 1a vez, ~45 días atrás)
    python tools/remates_boletin.py --mapa          # además regenera el mapa de la última corrida con los remates
    python tools/remates_boletin.py --mapa --copiar # ... y deja la copia fechada en la carpeta de Drive
    python tools/remates_boletin.py --diagnostico 14150
                                                    # baja UNA sección (PDF) y la guarda en runs/diagnostico boletin/
    python tools/remates_boletin.py --archivo "C:/ruta/seccion judicial.pdf" --id 15000
                                                    # lee una sección guardada a mano desde el navegador
Output: data/cache_remates.json (fuera de git) y, con --mapa, el mapa con la capa "Remates judiciales".
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src import remates  # noqa: E402
from src.config import load_config  # noqa: E402


def main() -> None:
    argv = sys.argv[1:]
    cfg = load_config(None)
    c = cfg["remates"]
    if "--diagnostico" in argv:
        sid = int(argv[argv.index("--diagnostico") + 1])
        r = remates.Boletin(c["boletin"]).raw(sid)
        out = ROOT / "runs" / "diagnostico boletin"
        out.mkdir(parents=True, exist_ok=True)
        ctype = r.headers.get("content-type", "")
        ext = "pdf" if "pdf" in ctype or r.content[:5] == b"%PDF-" else "html"
        (out / f"seccion {sid}.{ext}").write_bytes(r.content)
        text = remates.response_text(r.content, ctype)
        (out / f"seccion {sid}.txt").write_text(text, encoding="utf-8")
        kind, iso = remates.section_info(text)
        print(f"URL: {r.url}\nHTTP {r.status_code} · {r.headers.get('content-type')} · {len(r.content)} bytes ({ext}), "
              f"{len(text)} de texto")
        print(f"sección: {kind or 'no encontrada'} · fecha: {iso or 'no encontrada'} · "
              f"edictos separados: {len(remates.split_edictos(text))}")
        print("primeros renglones del texto:")
        for ln in text.splitlines()[:12]:
            print(f"  {ln[:110]}")
        print(f"guardado en: {out}")
        return
    if "--archivo" in argv:
        f = Path(argv[argv.index("--archivo") + 1])
        sid = int(argv[argv.index("--id") + 1]) if "--id" in argv else 0
        cache = remates.load_cache(ROOT / c["cache"])
        raw = f.read_bytes()
        if raw[:5] == b"%PDF-" or f.suffix.lower() in (".html", ".htm"):
            text = remates.response_text(raw, "application/pdf" if raw[:5] == b"%PDF-" else "text/html")
        else:
            text = raw.decode("utf-8", errors="replace")
        kind, iso, n = remates.ingest(cache, sid, text, c["partido"])
        remates.save_cache(ROOT / c["cache"], cache)
        print(f"{f.name}: sección {kind or '?'} del {iso or '?'}, {len(remates.split_edictos(text))} edictos, "
              f"{n} remates nuevos del partido")
    else:
        print("Leyendo el Boletín Oficial (una consulta cada "
              f"{c['boletin'].get('pausa_s', 3)} s)...")
        st = remates.update(cfg, ROOT)
        print(f"secciones leídas: {st['secciones']} · judiciales: {st['judiciales']} · "
              f"remates nuevos del partido: {st['remates_nuevos']}")
        for f in st["fallas"]:
            print(f"FALLA: {f}")
    cache = remates.load_cache(ROOT / c["cache"])
    print(f"remates guardados: {len(cache['remates'])} (en {c['cache']})")
    if "--mapa" in argv:
        from src import mapa
        run = mapa.latest_run(cfg["municipio"]["slug"])
        if run is None:
            sys.exit("no hay corridas con resultado.csv para armar el mapa")
        out = mapa.build(run, cfg)
        print(f"mapa: {out}")
        if "--copiar" in argv:
            print(f"copia -> {mapa.copy_out(out, run, cfg)}")


if __name__ == "__main__":
    main()
