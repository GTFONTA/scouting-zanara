"""Desktop shortcut "Mapas Scouting ZANARA" (Gonzalo, 17/12/2026).

Opens the partners' platform (map + listing of the 5 municipios, the claude.ai artifact that the
Friday task republishes) in its own Chrome window, without tabs or address bar, using the Chrome
profile where claude.ai is already signed in. Run once: `py -3 tools/acceso_escritorio.py`.
"""
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

URL = "https://claude.ai/artifact/5cehZJVbY7g7Fc8qdrCok4"
NAME = "Mapas Scouting ZANARA"
CHROME = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
          Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
          Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"]
EDGE = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
ICON = Path(__file__).resolve().parent / "escritorio" / "mapas_scouting.ico"


def make_icon(path: Path) -> None:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, size - 8, size - 8), radius=48, fill=(24, 52, 82))
    # street grid
    for x in (70, 128, 186):
        d.line((x, 24, x, size - 24), fill=(52, 86, 120), width=6)
    for y in (70, 128, 186):
        d.line((24, y, size - 24, y), fill=(52, 86, 120), width=6)
    # pin
    cx, cy, r = 128, 104, 58
    d.polygon([(cx - r * 0.72, cy + r * 0.62), (cx + r * 0.72, cy + r * 0.62), (cx, cy + r * 2.05)], fill=(232, 76, 61))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(232, 76, 61))
    d.ellipse((cx - r * 0.55, cy - r * 0.55, cx + r * 0.55, cy + r * 0.55), fill=(255, 255, 255))
    try:
        font = ImageFont.truetype("arialbd.ttf", 62)
    except OSError:
        font = ImageFont.load_default()
    d.text((cx, cy + 2), "Z", font=font, fill=(24, 52, 82), anchor="mm")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def main() -> None:
    make_icon(ICON)
    browser = next((p for p in CHROME if p.exists()), None)
    args = f'--profile-directory="Default" --app={URL}'
    if browser is None:
        browser, args = EDGE, f"--app={URL}"
    if not browser.exists():
        sys.exit("No encontré Chrome ni Edge.")
    ps = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d '{NAME}.lnk'));"
        f"$s.TargetPath='{browser}';"
        f"$s.Arguments='{args}';"
        f"$s.IconLocation='{ICON},0';"
        "$s.Description='Mapa y listado de oportunidades de los 5 municipios';"
        "$s.Save();"
        f"Join-Path $d '{NAME}.lnk'"
    )
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
    if out.returncode:
        sys.exit(out.stderr)
    print("Acceso creado:", out.stdout.strip())


if __name__ == "__main__":
    main()
