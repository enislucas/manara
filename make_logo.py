"""Generate the Manara logo v2: a premium neon lighthouse.

Design: no frame (the old double neon border read as heavy margins), an
edge-to-edge deep-navy tile, a big soft aura blooming from the lamp, a slim
supersampled lighthouse with layered neon bloom, soft beam cones, a sea
shimmer, and a corner vignette so the light pops. Cyan leads, purple carries
the ambience, magenta is only a thin accent. Pillow only, no new deps.

Rendered at 4x and downscaled (LANCZOS) so every edge is clean.
Outputs PNG sizes + a multi-size .ico.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = 512
S = 4                      # supersample factor
W = OUT * S                # working canvas
CYAN = (0, 229, 255)
MAG = (255, 45, 149)
PUR = (157, 78, 221)
ICE = (210, 250, 255)      # near-white cyan for the lamp core
ASSETS = Path(__file__).resolve().parent / "assets"


def px(v: float) -> int:
    return int(v * S)


def rounded_mask(size: int, radius: int) -> Image.Image:
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def soft_disc(size: int, peak: int) -> Image.Image:
    """A true round falloff: a blurred disc, then multiplied by a feathered
    inscribed circle so the alpha is EXACTLY zero at the sprite edge (Gaussian
    tails otherwise leave a faint square boundary on dark backgrounds)."""
    from PIL import ImageChops
    a = Image.new("L", (size, size), 0)
    c = size // 2
    r = size // 4
    ImageDraw.Draw(a).ellipse([c - r, c - r, c + r, c + r], fill=peak)
    a = a.filter(ImageFilter.GaussianBlur(size // 5))
    guard = Image.new("L", (size, size), 0)
    ImageDraw.Draw(guard).ellipse([6, 6, size - 6, size - 6], fill=255)
    guard = guard.filter(ImageFilter.GaussianBlur(size // 16))
    return ImageChops.multiply(a, guard)


def tinted_glow(size: int, color: tuple, peak: int) -> Image.Image:
    """A soft round glow sprite of the given color, alpha peaking at center."""
    spr = Image.new("RGBA", (size, size), color + (0,))
    spr.putalpha(soft_disc(size, peak))
    return spr


def background() -> Image.Image:
    """Deep-navy tile with a subtle vertical lift and a corner vignette."""
    top, bottom = (13, 19, 38), (6, 9, 18)
    grad = Image.linear_gradient("L").resize((W, W))  # black top -> white bottom
    bg = Image.composite(Image.new("RGB", (W, W), bottom), Image.new("RGB", (W, W), top), grad)
    img = bg.convert("RGBA")
    # faint purple ambience low in the tile, like light on haze
    img.alpha_composite(tinted_glow(px(700), PUR, 40), (px(-90), px(40)))
    return img


def lighthouse_paths():
    """Geometry (in 512-space, converted by px). Slimmer, taller, centered."""
    cx = 256
    return {
        "tower": [(cx - 34, 400), (cx + 34, 400), (cx + 21, 208), (cx - 21, 208)],
        "bands": [((cx - 27, 316), (cx + 27, 316)), ((cx - 30, 356), (cx + 30, 356))],
        "gallery": ((cx - 34, 208), (cx + 34, 208)),
        "gallery_rail": (cx - 27, 188, cx + 27, 208),
        "lamproom": (cx - 23, 156, cx + 23, 188),
        "roof": [(cx - 29, 156), (cx, 122), (cx + 29, 156)],
        "finial": ((cx, 122), (cx, 108)),
        "base1": ((cx - 66, 400), (cx + 66, 400)),
        "base2": ((cx - 50, 418), (cx + 50, 418)),
        "lamp": (cx, 172),
    }


def draw_lineart(d: ImageDraw.ImageDraw, wmul: float = 1.0) -> None:
    """The neon strokes; drawn identically on glow layers and the sharp layer."""
    g = lighthouse_paths()
    wid = lambda w: max(1, int(w * S * wmul))
    P = lambda pts: [(px(x), px(y)) for x, y in pts]

    # base platform
    d.line(P([g["base1"][0], g["base1"][1]]), fill=CYAN + (255,), width=wid(7))
    d.line(P([g["base2"][0], g["base2"][1]]), fill=CYAN + (255,), width=wid(5))
    # tower outline
    t = P(g["tower"])
    d.line(t + [t[0]], fill=CYAN + (255,), width=wid(6), joint="curve")
    # thin magenta accent bands
    for (a, b) in g["bands"]:
        d.line(P([a, b]), fill=MAG + (235,), width=wid(4))
    # gallery + rail
    d.line(P([g["gallery"][0], g["gallery"][1]]), fill=CYAN + (255,), width=wid(6))
    x0, y0, x1, y1 = g["gallery_rail"]
    d.rectangle([px(x0), px(y0), px(x1), px(y1)], outline=CYAN + (255,), width=wid(4))
    # lamp room
    x0, y0, x1, y1 = g["lamproom"]
    d.rectangle([px(x0), px(y0), px(x1), px(y1)], outline=CYAN + (255,), width=wid(5))
    # roof + finial
    d.line(P(g["roof"]), fill=CYAN + (255,), width=wid(6), joint="curve")
    d.line(P([g["finial"][0], g["finial"][1]]), fill=CYAN + (255,), width=wid(4))


def beams(img: Image.Image) -> None:
    """Two wide, soft light cones that fade with distance from the lamp."""
    g = lighthouse_paths()
    lamp = (px(g["lamp"][0]), px(g["lamp"][1]))
    layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.polygon([lamp, (px(2), px(84)), (px(30), px(238))], fill=CYAN + (66,))
    d.polygon([lamp, (px(510), px(84)), (px(482), px(238))], fill=CYAN + (66,))
    # distance falloff: multiply the beams by a big soft disc centered on the lamp
    big = px(1000)
    fall = Image.new("L", (W, W), 0)
    fall.paste(soft_disc(big, 255), (lamp[0] - big // 2, lamp[1] - big // 2))
    layer = Image.composite(layer, Image.new("RGBA", (W, W), (0, 0, 0, 0)), fall)
    layer = layer.filter(ImageFilter.GaussianBlur(px(6)))
    img.alpha_composite(layer)


def aura(img: Image.Image) -> None:
    """The big premium bloom around the lamp, layered cyan over purple."""
    g = lighthouse_paths()
    lamp = (px(g["lamp"][0]), px(g["lamp"][1]))

    def put(spr: Image.Image) -> None:
        img.alpha_composite(spr, (lamp[0] - spr.width // 2, lamp[1] - spr.height // 2))

    put(tinted_glow(px(760), PUR, 74))     # wide violet ambience
    put(tinted_glow(px(470), CYAN, 100))   # mid cyan halo
    put(tinted_glow(px(230), CYAN, 175))   # tight hot halo
    put(tinted_glow(px(96), ICE, 250))     # core


def sea(img: Image.Image) -> None:
    """A few fading shimmer lines under the base, like light on water."""
    layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rows = [(446, 150, 78), (462, 96, 52), (478, 60, 32)]
    for y, half, alpha in rows:
        d.line([(px(256 - half), px(y)), (px(256 + half), px(y))], fill=CYAN + (alpha,), width=px(2))
    layer = layer.filter(ImageFilter.GaussianBlur(px(2)))
    img.alpha_composite(layer)


def glint(img: Image.Image) -> None:
    """A four-point star sparkle on the lamp."""
    g = lighthouse_paths()
    cx, cy = g["lamp"]
    layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.line([(px(cx - 34), px(cy)), (px(cx + 34), px(cy))], fill=ICE + (220,), width=px(2))
    d.line([(px(cx), px(cy - 30)), (px(cx), px(cy + 30))], fill=ICE + (220,), width=px(2))
    layer = layer.filter(ImageFilter.GaussianBlur(px(1)))
    img.alpha_composite(layer)
    d2 = ImageDraw.Draw(img)
    r = px(7)
    d2.ellipse([px(cx) - r, px(cy) - r, px(cx) + r, px(cy) + r], fill=ICE + (255,))


def vignette(img: Image.Image) -> None:
    """Darken the corners so the aura reads brighter."""
    from PIL import ImageOps
    keep = Image.new("L", (W, W), 0)
    pad = px(6)
    ImageDraw.Draw(keep).ellipse([-pad * 14, -pad * 14, W + pad * 14, W + pad * 14], fill=255)
    keep = keep.filter(ImageFilter.GaussianBlur(px(60)))
    dark = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    dark.putalpha(ImageOps.invert(keep).point(lambda v: int(v * 0.55)))
    img.alpha_composite(dark)


def build() -> Image.Image:
    img = background()

    beams(img)
    aura(img)
    sea(img)

    # layered neon bloom: wide soft, tight bright, then the crisp line
    art = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw_lineart(ImageDraw.Draw(art))
    img.alpha_composite(art.filter(ImageFilter.GaussianBlur(px(10))))
    img.alpha_composite(art.filter(ImageFilter.GaussianBlur(px(3.2))))
    img.alpha_composite(art)

    glint(img)
    vignette(img)

    # clip to a gently rounded tile (small radius: nearly edge-to-edge)
    out = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    out.paste(img, (0, 0), rounded_mask(W, px(58)))
    return out.resize((OUT, OUT), Image.LANCZOS)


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
