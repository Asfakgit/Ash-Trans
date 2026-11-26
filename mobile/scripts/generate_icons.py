"""Generate the Android launcher icons, splash screens and store icon from the AshTrans logo.

Run from anywhere (uses the project's venv Pillow):
    ../.venv/bin/python scripts/generate_icons.py          # from mobile/
    npm run icons                                          # same thing

Source: ../assets/logo_hd.png (transparent PNG). Re-run after changing the logo.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

MOBILE = Path(__file__).resolve().parent.parent
ROOT = MOBILE.parent
RES = MOBILE / "android" / "app" / "src" / "main" / "res"
OUT = MOBILE / "resources"
SOURCE = ROOT / "assets" / "logo_hd.png"

BACKGROUND = (255, 255, 255, 255)      # adaptive icon background layer
SPLASH_BG = (244, 247, 245, 255)       # #f4f7f5, same as the web app
GREEN, BLUE = (34, 197, 94), (14, 165, 233)
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}
SPLASH_PORTRAIT = {"mdpi": (320, 480), "hdpi": (480, 800), "xhdpi": (720, 1280),
                   "xxhdpi": (960, 1600), "xxxhdpi": (1280, 1920)}
LANCZOS = Image.Resampling.LANCZOS
FONT = Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf")


def trimmed(img: Image.Image) -> Image.Image:
    """Crop the transparent margin and centre the logo on a square canvas."""
    box = img.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    img = img.crop(box)
    side = max(img.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(img, ((side - img.width) // 2, (side - img.height) // 2), img)
    return square


def logo_at(logo: Image.Image, size: int) -> Image.Image:
    return logo.resize((size, size), LANCZOS)


def tinted_tile(size: int) -> Image.Image:
    """White tile with a very soft green/blue glow (matches the web app icons)."""
    tile = Image.new("RGBA", (size, size), BACKGROUND)
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(glow)
    d.ellipse((-size * 0.3, -size * 0.3, size * 0.9, size * 0.9), fill=GREEN + (38,))
    d.ellipse((size * 0.2, size * 0.25, size * 1.3, size * 1.3), fill=BLUE + (34,))
    return Image.alpha_composite(tile, glow.filter(ImageFilter.GaussianBlur(size * 0.18)))


def masked(img: Image.Image, shape: str, radius_ratio: float = 0.22) -> Image.Image:
    size = img.width
    mask = Image.new("L", (size * 4, size * 4), 0)
    d = ImageDraw.Draw(mask)
    if shape == "circle":
        d.ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    else:
        d.rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), radius=int(size * 4 * radius_ratio), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask.resize((size, size), LANCZOS))
    return out


def legacy_icon(logo: Image.Image, px: int, shape: str) -> Image.Image:
    tile = tinted_tile(px)
    inner = int(px * (0.74 if shape == "circle" else 0.80))
    tile.alpha_composite(logo_at(logo, inner), ((px - inner) // 2, (px - inner) // 2))
    return masked(tile, shape)


def foreground(logo: Image.Image, px: int) -> Image.Image:
    """108dp adaptive foreground; the logo stays inside the 66dp safe circle."""
    layer = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    inner = int(px * 60 / 108)
    layer.alpha_composite(logo_at(logo, inner), ((px - inner) // 2, (px - inner) // 2))
    return layer


def splash(logo: Image.Image, width: int, height: int) -> Image.Image:
    img = Image.new("RGBA", (width, height), SPLASH_BG)
    unit = min(width, height)
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(glow)
    d.ellipse((-unit * 0.4, -unit * 0.4, unit * 0.7, unit * 0.6), fill=GREEN + (40,))
    d.ellipse((width - unit * 0.7, height - unit * 0.6, width + unit * 0.4, height + unit * 0.4), fill=BLUE + (36,))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(unit * 0.2)))
    size = int(unit * 0.34)
    top = (height - size) // 2 - int(unit * 0.06)
    img.alpha_composite(logo_at(logo, size), ((width - size) // 2, top))
    if FONT.is_file():
        font = ImageFont.truetype(str(FONT), max(12, int(unit * 0.075)))
        d = ImageDraw.Draw(img)
        text = "AshTrans"
        w = d.textlength(text, font=font)
        d.text(((width - w) / 2, top + size + unit * 0.03), text, font=font, fill=(12, 26, 18))
    return img.convert("RGB")


def write_xml(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main() -> None:
    logo = trimmed(Image.open(SOURCE).convert("RGBA"))
    OUT.mkdir(exist_ok=True)

    for name, scale in DENSITIES.items():
        folder = RES / f"mipmap-{name}"
        folder.mkdir(parents=True, exist_ok=True)
        legacy = int(48 * scale)
        layer = int(108 * scale)
        legacy_icon(logo, legacy, "square").save(folder / "ic_launcher.png", optimize=True)
        legacy_icon(logo, legacy, "circle").save(folder / "ic_launcher_round.png", optimize=True)
        foreground(logo, layer).save(folder / "ic_launcher_foreground.png", optimize=True)
        (folder / "ic_launcher_monochrome.png").unlink(missing_ok=True)  # no themed icon: the logo is a solid shape

    adaptive = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/ic_launcher_background"/>
    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>
</adaptive-icon>
"""
    write_xml(RES / "mipmap-anydpi-v26" / "ic_launcher.xml", adaptive)
    write_xml(RES / "mipmap-anydpi-v26" / "ic_launcher_round.xml", adaptive)
    write_xml(RES / "values" / "ic_launcher_background.xml", """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="ic_launcher_background">#FFFFFF</color>
</resources>
""")
    # Capacitor's template ships a vector icon (its own logo) we no longer reference.
    for stale in (RES / "drawable" / "ic_launcher_background.xml",
                  RES / "drawable-v24" / "ic_launcher_foreground.xml"):
        stale.unlink(missing_ok=True)

    for name, (w, h) in SPLASH_PORTRAIT.items():
        for orient, size in (("port", (w, h)), ("land", (h, w))):
            folder = RES / f"drawable-{orient}-{name}"
            folder.mkdir(parents=True, exist_ok=True)
            splash(logo, *size).save(folder / "splash.png", optimize=True)
    splash(logo, 480, 320).save(RES / "drawable" / "splash.png", optimize=True)

    # Store icon (512, full-bleed square: Play applies its own mask) and the launcher page logo.
    store = tinted_tile(512)
    store.alpha_composite(logo_at(logo, 400), (56, 56))
    store.convert("RGB").save(OUT / "play-store-icon-512.png", optimize=True)
    logo_at(logo, 256).save(MOBILE / "www" / "logo.png", optimize=True)

    # Contact sheet to eyeball the result: legacy, round, adaptive with circle and squircle masks.
    cell, pad = 192, 24
    sheet = Image.new("RGBA", (pad + 4 * (cell + pad), cell + 2 * pad), (230, 234, 231, 255))
    fg = Image.open(RES / "mipmap-xxxhdpi" / "ic_launcher_foreground.png")
    full = Image.alpha_composite(Image.new("RGBA", fg.size, BACKGROUND), fg)
    crop = (fg.width - int(fg.width * 72 / 108)) // 2  # visible 72dp of the 108dp layers
    visible = full.crop((crop, crop, fg.width - crop, fg.height - crop)).resize((cell, cell), LANCZOS)
    tiles = [
        Image.open(RES / "mipmap-xxxhdpi" / "ic_launcher.png").resize((cell, cell), LANCZOS),
        Image.open(RES / "mipmap-xxxhdpi" / "ic_launcher_round.png").resize((cell, cell), LANCZOS),
        masked(visible, "circle"),
        masked(visible, "square", 0.3),
    ]
    for i, tile in enumerate(tiles):
        sheet.alpha_composite(tile.convert("RGBA"), (pad + i * (cell + pad), pad))
    sheet.save(OUT / "icon-contact-sheet.png")
    print("Icons and splash screens written to", RES)


if __name__ == "__main__":
    main()
