"""Create the black-and-yellow 24/7 Live Creator logo assets."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
WEB_PUBLIC = ROOT / "web" / "public"
BLACK = (16, 15, 13, 255)
INK = (11, 10, 9, 255)
YELLOW = (255, 212, 66, 255)
YELLOW_DIM = (214, 168, 42, 255)


def font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("seguibl.ttf", "arialbd.ttf", "segoeuib.ttf", "impact.ttf"):
        path = Path(r"C:\Windows\Fonts") / name
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def draw_logo(size: int = 1024) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    scale = size / 1024

    def s(value: float) -> int:
        return int(round(value * scale))

    draw.rounded_rectangle((s(24), s(24), s(1000), s(1000)), radius=s(220), fill=BLACK)

    # Thick live ring stays readable on a desktop icon.
    ring = (s(118), s(118), s(906), s(906))
    draw.ellipse(ring, outline=YELLOW, width=max(8, s(72)))

    # Solid live tally on the ring.
    draw.ellipse((s(742), s(128), s(878), s(264)), fill=YELLOW)
    draw.ellipse((s(778), s(164), s(842), s(228)), fill=BLACK)

    draw.text((s(512), s(430)), "24", font=font(s(360)), fill=YELLOW, anchor="mm")
    draw.text((s(512), s(690)), "/7", font=font(s(250)), fill=YELLOW, anchor="mm")
    return image


def save_ico(png: Image.Image, dest: Path) -> None:
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    png.save(dest, format="ICO", sizes=sizes)


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    WEB_PUBLIC.mkdir(exist_ok=True)
    logo = draw_logo(1024)
    logo.save(ASSETS / "app.png")
    save_ico(logo, ASSETS / "app.ico")
    logo.resize((256, 256), Image.Resampling.LANCZOS).save(WEB_PUBLIC / "logo.png")
    logo.resize((64, 64), Image.Resampling.LANCZOS).save(WEB_PUBLIC / "favicon.png")
    print("Logo assets ready")


if __name__ == "__main__":
    main()
