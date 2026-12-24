#!/usr/bin/env python3
"""
generate_icon.py — render the NordEditor logo (assets/nordeditor.svg) into
every icon the desktop app needs:

    assets/icon.png                     256×256, used by the running app
    assets/icon.ico                     Windows icon (several sizes)
    assets/icons/<size>/nordeditor.png  16 … 512 px, installed by build-deb.sh

Run it again whenever the SVG changes.
Requires:  pip install cairosvg Pillow
"""

import io
import os

import cairosvg
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(ROOT, "assets", "nordeditor.svg")
SIZES = [16, 24, 32, 48, 64, 128, 256, 512]


def render(size):
    png = cairosvg.svg2png(url=SVG, output_width=size, output_height=size)
    return Image.open(io.BytesIO(png)).convert("RGBA")


def main():
    assets = os.path.join(ROOT, "assets")
    for size in SIZES:
        folder = os.path.join(assets, "icons", str(size))
        os.makedirs(folder, exist_ok=True)
        render(size).save(os.path.join(folder, "nordeditor.png"))
        print(f"Saved assets/icons/{size}/nordeditor.png")

    render(256).save(os.path.join(assets, "icon.png"))
    print("Saved assets/icon.png")

    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = [render(s) for s in ico_sizes]
    frames[-1].save(os.path.join(assets, "icon.ico"), format="ICO",
                    sizes=[(s, s) for s in ico_sizes], append_images=frames[:-1])
    print("Saved assets/icon.ico")


if __name__ == "__main__":
    main()
