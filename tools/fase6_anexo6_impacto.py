"""Fase 6: how much the drawn pulmones of the Anexo VI change the calculator, parcel by parcel.

For every padrón parcel in a block with an Anexo VI sheet and a zone with calculator rules, m2 of multifamiliar with
the sheet (drawn pulmón / fondo libre the sheet fixes) and without it (formula E = k x A, as before).
Output: runs/fase6_anexo6/impacto.csv and a summary on screen.

Usage: python tools/fase6_anexo6_impacto.py
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.calculadora import Calculadora, _block_key  # noqa: E402
from src.padron import Padron  # noqa: E402


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    z, c = cfg["zonificacion"], cfg["parcela"]
    padron = Padron(c["padron"], ROOT / z["calles_geojson"], ROOT, ROOT / z["zonas_geojson"], c.get("parametros"))
    con = Calculadora(padron, c["padron"])
    sin = Calculadora(padron, c["padron"])
    sin.sheets = {}
    rows = []
    for i, p in enumerate(padron.parcels):
        sheet = con.sheets.get(_block_key(p["cca"]))
        if not sheet or p["area"] < 100:
            continue
        zones = padron.zone_of(p["g"])
        if not zones or not con.available(zones[0][0]):
            continue
        zone, s = zones[0][0], p["area"]
        a, b = sin.calc([i], zone, s), con.calc([i], zone, s)
        if not a or not b:
            continue
        rows.append({"partida": p["pda"], "cca": p["cca"], "lamina": sheet["clave"], "estado_lamina": sheet["estado"],
                     "zona": zone, "superficie": round(s), "permitido": b["permitido"],
                     "m2_formula": a["m2"], "m2_lamina": b["m2"], "dif_m2": b["m2"] - a["m2"],
                     "huella_formula": a.get("huella_m2"), "huella_lamina": b.get("huella_m2"),
                     "tope_formula": a["tope"], "tope_lamina": b["tope"],
                     "notas_lamina": "; ".join(b["notas"])})
    df = pd.DataFrame(rows)
    out = ROOT / "runs" / "fase6_anexo6"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "impacto.csv", index=False, encoding="utf-8-sig")
    ok = df[df["permitido"]]
    print(f"parcelas en manzanas con lámina y zona con calculadora: {len(df)} (multifamiliar permitido: {len(ok)})")
    print("estado de la lámina:", dict(Counter(df["estado_lamina"])))
    for lab, sel in (("suben", ok["dif_m2"] > 0), ("bajan", ok["dif_m2"] < 0), ("igual", ok["dif_m2"] == 0)):
        part = ok[sel]
        print(f"  {lab}: {len(part)}" + (f" (mediana {part['dif_m2'].median():+.0f} m2, "
                                        f"{(part['dif_m2'] / part['m2_formula'].clip(lower=1)).median():+.0%})"
                                        if len(part) and lab != "igual" else ""))
    print("tope con la lámina:", dict(Counter(ok["tope_lamina"])), "| con la fórmula:", dict(Counter(ok["tope_formula"])))
    big = ok.reindex(ok["dif_m2"].abs().sort_values(ascending=False).index).head(12)
    print(big[["lamina", "zona", "superficie", "m2_formula", "m2_lamina", "tope_formula", "tope_lamina"]].to_string(index=False))


if __name__ == "__main__":
    main()
