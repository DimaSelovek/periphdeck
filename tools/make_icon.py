r"""Draw the Devices app icon: gradient squircle with three mixer sliders.
Writes app/ui/img/icon.png (256 px, tray + page) and app/icon.ico (exe/window, 16..256 px).
    .venv\Scripts\python tools\make_icon.py
"""
import os

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 1024  # drawn large, then downsampled for smooth edges


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def gradient(size, c1, c2):
    """Diagonal gradient, top-left c1 -> bottom-right c2."""
    g = Image.new("RGB", (size, size))
    px = g.load()
    for y in range(size):
        for x in range(size):
            px[x, y] = lerp(c1, c2, (x + y) / (2 * size - 2))
    return g


def draw(size=S):
    pad, rad = int(size * 0.06), int(size * 0.23)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((pad, pad, size - pad, size - pad), radius=rad, fill=255)

    bg = gradient(size, (124, 92, 255), (34, 211, 238)).convert("RGBA")
    # soft light from the top
    glow = Image.new("L", (size, size), 0)
    ImageDraw.Draw(glow).ellipse((-size * 0.3, -size * 0.75, size * 1.3, size * 0.45), fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(size * 0.06))
    bg = Image.composite(Image.new("RGBA", (size, size), (255, 255, 255, 255)), bg, glow)

    icon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    icon.paste(bg, (0, 0), mask)

    # three sliders: track + knob, knobs at different heights
    fg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(fg)
    top, bottom = size * 0.25, size * 0.75
    tw, kr = size * 0.045, size * 0.085
    for cx, ky in ((0.31, 0.60), (0.50, 0.38), (0.69, 0.54)):
        x = size * cx
        d.rounded_rectangle((x - tw / 2, top, x + tw / 2, bottom), radius=tw / 2, fill=(255, 255, 255, 120))
        y = size * ky
        d.ellipse((x - kr, y - kr, x + kr, y + kr), fill=(255, 255, 255, 255))

    # shadow under the glyph
    shadow = Image.new("RGBA", (size, size), (20, 10, 60, 0))
    alpha = fg.split()[3].filter(ImageFilter.GaussianBlur(size * 0.02)).point(lambda a: a * 0.35)
    shadow.putalpha(ImageChops.multiply(alpha, mask))
    shadow = ImageChops.offset(shadow, 0, int(size * 0.015))
    icon = Image.alpha_composite(icon, shadow)
    icon = Image.alpha_composite(icon, fg)
    return icon


def main():
    big = draw()
    png = big.resize((256, 256), Image.LANCZOS)
    png.save(os.path.join(ROOT, "app", "ui", "img", "icon.png"))
    big.resize((256, 256), Image.LANCZOS).save(
        os.path.join(ROOT, "app", "icon.ico"), sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("ok")


if __name__ == "__main__":
    main()
