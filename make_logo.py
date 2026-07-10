"""Generate the Manara logo: a neon lighthouse in a purple-blue cyberpunk
style (rounded dark tile, cyan-outer / magenta-inner neon frame, glowing glyph).
Outputs PNG sizes + a multi-size .ico.
No new dependencies: Pillow only.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

W = 512
BG = (10, 14, 26, 255)
CYAN = (0, 229, 255)
MAG = (255, 45, 149)
PUR = (157, 78, 221)
ASSETS = Path(__file__).resolve().parent / "assets"


def rounded_mask(size: int, radius: int) -> Image.Image:
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def draw_shapes(d: ImageDraw.ImageDraw) -> None:
    """The neon line-art, drawn identically onto the glow layer and the sharp layer."""
    # double neon frame
    d.rounded_rectangle([34, 34, W - 34, W - 34], radius=60, outline=CYAN + (255,), width=12)
    d.rounded_rectangle([56, 56, W - 56, W - 56], radius=44, outline=MAG + (255,), width=7)

    cx = 256
    # base platform
    d.line([(180, 372), (332, 372)], fill=CYAN + (255,), width=10)
    d.line([(196, 388), (316, 388)], fill=CYAN + (255,), width=8)
    # tower (tapered), drawn as outline
    tower = [(206, 372), (300, 372), (286, 196), (226, 196)]
    d.line(tower + [tower[0]], fill=CYAN + (255,), width=9, joint="curve")
    # magenta bands across the tower
    d.line([(214, 300), (292, 300)], fill=MAG + (255,), width=9)
    d.line([(210, 336), (296, 336)], fill=MAG + (255,), width=9)
    # gallery platform under the lamp
    d.line([(214, 196), (292, 196)], fill=CYAN + (255,), width=9)
    d.rectangle([222, 176, 284, 196], outline=CYAN + (255,), width=7)
    # lamp room
    d.rectangle([224, 146, 282, 178], outline=CYAN + (255,), width=8)
    # roof
    d.line([(216, 146), (256, 112), (290, 146)], fill=CYAN + (255,), width=9, joint="curve")
    # light core
    d.ellipse([242, 150, 270, 178], fill=CYAN + (255,))


def draw_beams(size_img: Image.Image) -> None:
    """Two soft light cones from the lamp, low alpha, behind the tower."""
    beams = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    bd = ImageDraw.Draw(beams)
    lamp = (256, 162)
    bd.polygon([lamp, (92, 120), (120, 214)], fill=CYAN + (46,))
    bd.polygon([lamp, (420, 120), (392, 214)], fill=CYAN + (46,))
    bd.polygon([lamp, (150, 96), (206, 150)], fill=MAG + (30,))
    bd.polygon([lamp, (362, 96), (306, 150)], fill=MAG + (30,))
    beams = beams.filter(ImageFilter.GaussianBlur(3))
    size_img.alpha_composite(beams)


def build() -> Image.Image:
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    bg = Image.new("RGBA", (W, W), BG)
    img.paste(bg, (0, 0), rounded_mask(W, 90))

    draw_beams(img)

    glow = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw_shapes(ImageDraw.Draw(glow))
    glow_blur = glow.filter(ImageFilter.GaussianBlur(9))
    img.alpha_composite(glow_blur)
    img.alpha_composite(glow_blur)  # twice for a stronger neon bloom

    sharp = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw_shapes(ImageDraw.Draw(sharp))
    img.alpha_composite(sharp)

    # clip everything to the rounded tile
    out = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    out.paste(img, (0, 0), rounded_mask(W, 90))
    return out


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    logo = build()
    logo.save(ASSETS / "manara-logo.png")
    logo.resize((128, 128), Image.LANCZOS).save(ASSETS / "manara-logo-128.png")
    ico = logo.resize((256, 256), Image.LANCZOS)
    ico.save(ASSETS / "manara.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print("wrote assets/manara-logo.png, manara-logo-128.png, manara.ico")


if __name__ == "__main__":
    main()
