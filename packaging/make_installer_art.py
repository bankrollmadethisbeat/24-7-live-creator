"""Build installer wizard images: 24/7 Live Creator main, BMTB small."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
PACK = ROOT / "packaging"
WEB_PUBLIC = ROOT / "web" / "public"
SOURCE = Path(
    r"C:\Users\bankr\.cursor\projects\c-Users-bankr-OneDrive-Desktop-DRECASHLIVE"
    r"\assets\619459034_871321148987713_5187003593404457313_n__1_-15482f67-f893-4b73-8e82-6ddd4542de24.png"
)
TRANSPARENT = (0, 0, 0, 0)
YELLOW = (255, 212, 66, 255)
CREAM = (255, 244, 214, 255)


def knock_out_black(image: Image.Image) -> Image.Image:
    cleaned = image.convert("RGBA")
    pixels = cleaned.load()
    width, height = cleaned.size
    for y in range(height):
        for x in range(width):
            r, g, b, a = pixels[x, y]
            if a < 20 or (r < 28 and g < 28 and b < 28):
                pixels[x, y] = TRANSPARENT
    return cleaned


def crop_bmtb(src: Path) -> Image.Image:
    image = knock_out_black(Image.open(src))
    pixels = image.load()
    width, height = image.size
    min_x, min_y, max_x, max_y = width, height, 0, 0
    for y in range(height):
        for x in range(width):
            r, g, b, a = pixels[x, y]
            if a > 20 and (r > 40 or g > 40 or b > 40):
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)
    pad = 18
    box = (
        max(min_x - pad, 0),
        max(min_y - pad, 0),
        min(max_x + pad + 1, width),
        min(max_y + pad + 1, height),
    )
    return knock_out_black(image.crop(box))


def fit(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    canvas = Image.new("RGBA", size, TRANSPARENT)
    fitted = image.copy()
    fitted.thumbnail(size, Image.Resampling.LANCZOS)
    x = (size[0] - fitted.width) // 2
    y = (size[1] - fitted.height) // 2
    canvas.alpha_composite(fitted, (x, y))
    return canvas


def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    names = (
        ("segoeuib.ttf", "arialbd.ttf", "calibrib.ttf")
        if bold
        else ("segoeui.ttf", "arial.ttf", "calibri.ttf")
    )
    for name in names:
        path = Path(r"C:\Windows\Fonts") / name
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def make_small(logo: Image.Image, width: int, height: int) -> Image.Image:
    canvas = Image.new("RGBA", (width, height), TRANSPARENT)
    inset = max(1, width // 28)
    mark = fit(logo, (width - inset * 2, height - inset * 2))
    canvas.alpha_composite(mark, (inset, inset))
    return canvas


def make_large(app_icon: Image.Image, bmtb: Image.Image) -> Image.Image:
    width, height = 492, 954
    canvas = Image.new("RGBA", (width, height), (12, 11, 9, 255))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, width, 10), fill=YELLOW)
    draw.rectangle((0, height - 10, width, height), fill=YELLOW)

    icon = app_icon.convert("RGBA").resize((236, 236), Image.Resampling.LANCZOS)
    canvas.alpha_composite(icon, ((width - 236) // 2, 168))

    title = font(42, True)
    subtitle = font(22, False)
    draw.text((width // 2, 440), "24/7", font=title, fill=YELLOW, anchor="mm")
    draw.text((width // 2, 492), "LIVE CREATOR", font=title, fill=CREAM, anchor="mm")
    draw.text((width // 2, 538), "YouTube 24/7 live", font=subtitle, fill=(196, 176, 122, 255), anchor="mm")

    badge = fit(bmtb, (168, 72))
    canvas.alpha_composite(badge, ((width - 168) // 2, height - 118))
    return canvas


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    PACK.mkdir(exist_ok=True)
    WEB_PUBLIC.mkdir(exist_ok=True)
    bmtb = crop_bmtb(SOURCE)
    bmtb.save(ASSETS / "bmtb-logo.png")
    bmtb.save(WEB_PUBLIC / "company-logo.png")
    app_icon = Image.open(ASSETS / "app.png")

    make_small(bmtb, 55, 58).save(PACK / "wizard-small.png")
    make_small(bmtb, 110, 116).save(PACK / "wizard-small-2x.png")
    make_small(bmtb, 165, 174).save(PACK / "wizard-small-3x.png")
    make_large(app_icon, bmtb).save(PACK / "wizard-large.png")
    print("Installer art ready")


if __name__ == "__main__":
    main()
