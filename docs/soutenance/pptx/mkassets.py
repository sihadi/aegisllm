"""Prépare les images de la soutenance : fonds, logo, schémas recadrés, captures.

Lancement (depuis aegisllm/) :
    uv run --no-project --with pillow python docs/soutenance/pptx/mkassets.py \\
        <dossier_captures> <dossier_schemas>
"""

from __future__ import annotations

import math
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).parent / "assets"
W, H = 2667, 1500  # 16:9 (13,33 x 7,5 pouces à 200 dpi)

NIGHT = (20, 11, 51)
VIOLET = (124, 58, 237)
MAGENTA = (236, 72, 153)
CYAN = (6, 182, 212)
AMBER = (245, 158, 11)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def hexgrid(draw, color, size=70, width=2):
    dx, dy = size * math.sqrt(3), size * 1.5
    for row in range(int(H / dy) + 2):
        for col in range(int(W / dx) + 2):
            cx = col * dx + (dx / 2 if row % 2 else 0)
            cy = row * dy
            pts = [
                (
                    cx + size * math.cos(math.radians(60 * k + 30)),
                    cy + size * math.sin(math.radians(60 * k + 30)),
                )
                for k in range(6)
            ]
            draw.polygon(pts, outline=color, width=width)


def background(name, glow_a, glow_b):
    img = Image.new("RGB", (W, H), NIGHT)
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((W * 0.55, -H * 0.45, W * 1.35, H * 0.75), fill=glow_a)
    g.ellipse((-W * 0.35, H * 0.45, W * 0.40, H * 1.45), fill=glow_b)
    glow = glow.filter(ImageFilter.GaussianBlur(260))
    img = Image.blend(img, glow, 0.55)
    img = Image.blend(img, Image.new("RGB", (W, H), NIGHT), 0.25)
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hexgrid(ImageDraw.Draw(grid), (196, 181, 253, 26))
    img.paste(grid, (0, 0), grid)
    img.save(OUT / name, optimize=True)


def logo(name, px=600):
    """Bouclier en dégradé violet → magenta → ambre, comme ui/assets/logo.svg."""
    s = 4
    big = px * s
    grad = Image.new("RGB", (big, big))
    gd = ImageDraw.Draw(grad)
    for y in range(big):
        t = y / big
        col = lerp(VIOLET, MAGENTA, t * 2) if t < 0.5 else lerp(MAGENTA, AMBER, (t - 0.5) * 2)
        gd.line([(0, y), (big, y)], fill=col)
    mask = Image.new("L", (big, big), 0)
    m = ImageDraw.Draw(mask)
    c, top = big / 2, big * 0.06
    shield = [
        (c, top),
        (big * 0.88, big * 0.2),
        (big * 0.84, big * 0.58),
        (c, big * 0.95),
        (big * 0.16, big * 0.58),
        (big * 0.12, big * 0.2),
    ]
    m.polygon(shield, fill=255)
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    w = int(big * 0.07)
    d.line(
        [(big * 0.32, big * 0.5), (big * 0.45, big * 0.64), (big * 0.70, big * 0.36)],
        fill="white",
        width=w,
        joint="curve",
    )
    img.resize((px, px), Image.LANCZOS).save(OUT / name)


def crop(src: Path, name, box=None):
    im = Image.open(src).convert("RGB")
    if box:
        im = im.crop(box)
    im.save(OUT / name, optimize=True)


def main():
    caps, figs = Path(sys.argv[1]), Path(sys.argv[2])
    OUT.mkdir(exist_ok=True)
    background("bg_dark.png", VIOLET, MAGENTA)
    logo("logo.png")
    crop(figs / "architecture.png", "architecture.png", (96, 240, 2700, 1620))
    for f in ["docker", "promotion", "surveillance", "recall", "familles"]:
        crop(figs / f"{f}.png", f"{f}.png")
    # schémas du rapport : on retire leur titre de figure (« 5.5 Le pipeline DVC »…)
    crop(figs / "dvc.png", "dvc.png", (0, 95, 1723, 528))
    crop(figs / "entree.png", "entree.png", (0, 135, 1713, 416))  # avec les étiquettes de décision
    for f in caps.glob("*.png"):
        shutil.copy(f, OUT / f.name)
    tops = [
        "grafana_securite",
        "revue",
        "08_modeles",
        "07_accueil_admin",
        "sombre_surveillance",
        "redteam",
    ]
    for f in tops:  # pages longues : on garde le haut, au format 16:10
        with Image.open(OUT / f"{f}.png") as im:
            w, h = im.size
        crop(OUT / f"{f}.png", f"{f}_top.png", (0, 0, w, min(h, round(w * 10 / 16))))
    tools = {  # diapositive « outils » : zone utile de chaque interface, au format 1,9:1
        "mlflow_registre": (200, 30, 1440, 683),
        "minio": (0, 0, 1100, 580),
        "langfuse_trace": (210, 40, 1440, 687),
        "prometheus": (0, 0, 1440, 758),
    }
    for f, box in tools.items():
        crop(OUT / f"{f}.png", f"{f}_tool.png", box)
    print("assets :", len(list(OUT.glob("*.png"))))


if __name__ == "__main__":
    main()
