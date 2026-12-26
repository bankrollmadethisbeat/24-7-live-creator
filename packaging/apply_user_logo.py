"""Install the user's 24/7 LIVE badge as the app logo."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path(
    r"C:\Users\bankr\.cursor\projects\c-Users-bankr-OneDrive-Desktop-DRECASHLIVE"
    r"\assets\Golden_24_7_Live_Badge-e691b65a-3e39-4c40-b79c-b1f3901be515.png"
)
ASSETS = ROOT / "assets"
WEB_PUBLIC = ROOT / "web" / "public"


def make_icon(src: Path) -> Image.Image:
    image = Image.open(src).convert("RGBA")
    width, height = image.size
    pixels = image.load()
    cx = (width - 1) / 2
    cy = (height - 1) / 2
    radius = 0.0
    for y in range(height):
        for x in range(width):
            r, g, b, a = pixels[x, y]
            if a > 20 and (r > 28 or g > 28 or b > 28):
                radius = max(radius, ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5)
    radius = min(max(radius + 4, 1), min(cx, cy))
    for y in range(height):
        for x in range(width):
            if ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 > radius:
                pixels[x, y] = (0, 0, 0, 0)
    pad = 8
    box = (
        max(int(cx - radius - pad), 0),
        max(int(cy - radius - pad), 0),
        min(int(cx + radius + pad) + 1, width),
        min(int(cy + radius + pad) + 1, height),
    )
    cropped = image.crop(box)
    canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    fitted = cropped.copy()
    fitted.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    canvas.alpha_composite(fitted, ((1024 - fitted.width) // 2, (1024 - fitted.height) // 2))
    return canvas


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    WEB_PUBLIC.mkdir(exist_ok=True)
    logo = make_icon(SOURCE)
    logo.save(ASSETS / "app.png")
    logo.save(ASSETS / "user-logo.png")
    logo.save(
        ASSETS / "app.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    logo.resize((256, 256), Image.Resampling.LANCZOS).save(WEB_PUBLIC / "logo.png")
    logo.resize((64, 64), Image.Resampling.LANCZOS).save(WEB_PUBLIC / "favicon.png")
    print("User logo applied")


if __name__ == "__main__":
    main()
