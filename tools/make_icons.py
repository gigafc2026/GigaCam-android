"""Membuat ikon aplikasi (Windows .ico + Android mipmap) tanpa aset eksternal.

    python tools/make_icons.py

Menghasilkan:
    assets/gigamastercam.ico
    android/app/src/main/res/mipmap-*/ic_launcher.png
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

BASE_DIR = Path(__file__).resolve().parent.parent
ICO_PATH = BASE_DIR / "assets" / "gigamastercam.ico"
ANDROID_RES = BASE_DIR / "android" / "app" / "src" / "main" / "res"

BG = (11, 15, 20, 255)
ACCENT = (78, 161, 255, 255)
LENS = (6, 10, 16, 255)
HIGHLIGHT = (230, 237, 245, 220)

MIPMAPS = {
    "mdpi": 48,
    "hdpi": 72,
    "xhdpi": 96,
    "xxhdpi": 144,
    "xxxhdpi": 192,
}


def render(px: int) -> Image.Image:
    """Gambar satu ikon berukuran px (kamera sederhana di kotak gelap)."""
    scale = 4
    size = px * scale
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=BG
    )
    # Badan kamera.
    draw.rounded_rectangle(
        [int(size * 0.14), int(size * 0.31), int(size * 0.86), int(size * 0.73)],
        radius=int(size * 0.10),
        fill=ACCENT,
    )
    # Lensa.
    cx, cy = size / 2, size * 0.52
    outer = size * 0.155
    draw.ellipse([cx - outer, cy - outer, cx + outer, cy + outer], fill=LENS)
    inner = size * 0.082
    draw.ellipse([cx - inner, cy - inner, cx + inner, cy + inner], fill=ACCENT)
    # Kilau kecil di pojok lensa.
    draw.ellipse(
        [int(size * 0.615), int(size * 0.36), int(size * 0.675), int(size * 0.42)],
        fill=HIGHLIGHT,
    )
    return image.resize((px, px), Image.LANCZOS)


def main() -> int:
    ICO_PATH.parent.mkdir(parents=True, exist_ok=True)
    icon = render(512)
    icon.save(
        ICO_PATH,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("windows :", ICO_PATH.relative_to(BASE_DIR))

    for folder, px in MIPMAPS.items():
        target = ANDROID_RES / f"mipmap-{folder}" / "ic_launcher.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        render(px).save(target, format="PNG")
        print(f"android : {target.relative_to(BASE_DIR)} ({px}px)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
