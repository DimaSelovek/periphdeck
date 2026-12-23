"""Non-activating, click-through battery display on the secondary taskbar."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import threading
import json
import winreg
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

u, g = c.WinDLL("user32"), c.WinDLL("gdi32")
# Windows USER/GDI handles fit in 32 bits even in a 64-bit process.
TITLE = "Devices Battery Panel"


# Container, content, inactive track. Match the headset and mouse pages.
TONES = {
    "headset": (("#ffd8eb", "#601442", "#dfa6c4"), ("#602947", "#ffb5df", "#904e72")),
    "mouse": (("#a0f4d0", "#003927", "#67c5a1"), ("#004b36", "#91f5ca", "#287960")),
    "low": (("#ffe68c", "#533d00", "#d4b852"), ("#594400", "#ffe072", "#92742a")),
    "critical": (("#ffdad6", "#a00016", "#eea7a4"), ("#79001b", "#ffb4ad", "#ab4051")),
    "offline": (("#e6e3ed", "#585563", None), ("#393842", "#cbc7d5", None)),
}


def taskbar_dark():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return not winreg.QueryValueEx(key, "SystemUsesLightTheme")[0]
    except OSError:
        return True


@lru_cache(maxsize=1)
def panel_font():
    try:
        font = ImageFont.truetype(str(Path(__file__).parent / "ui" / "Roboto.ttf"), 55)
        font.set_variation_by_name("Bold")
        return font
    except (OSError, ValueError, AttributeError):
        return ImageFont.truetype("segoeuib.ttf", 55)


def render(width, height, values, dark=True):
    im = Image.new("RGBA", (624, 128))
    d = ImageDraw.Draw(im)
    for i, value in enumerate(values):
        tone = ("offline" if value is None else "critical" if value <= 10 else
                "low" if value <= 30 else ("headset", "mouse")[i])
        bg, color, track = TONES[tone][dark]
        left = i * 318
        d.rounded_rectangle((left, 0, left+305, 127), 63, bg)
        inner = left if i else left+150
        d.rounded_rectangle((inner, 0, inner+155, 127), 22, bg)
        x = left + (77 if not i else 61)
        cx = x + 126
        if i == 0:
            d.arc((x-36, 25, x+36, 99), 180, 360, color, 9)
            for ear in (x-36, x+9):
                d.rounded_rectangle((ear, 57, ear+27, 101), 9, color)
        else:
            d.rounded_rectangle((x-28, 24, x+28, 103), 27, color)
            d.line((x-28, 60, x+28, 60), bg, 6)
            d.line((x, 24, x, 60), bg, 6)
        if value is not None:
            d.rounded_rectangle((cx-64, 86, cx+64, 97), 5, track)
            if value > 0:
                end = cx-64 + max(10, round(128*min(value, 100)/100))
                d.rounded_rectangle((cx-64, 86, end, 97), 5, color)
        d.text((cx, 61 if value is None else 49), "—" if value is None else f"{value}%",
               font=panel_font(), anchor="mm", fill=color)
    return im.resize((width, height), Image.Resampling.LANCZOS)


def paint(hwnd, x, y, image):
    width, height = image.size
    dc = g.CreateCompatibleDC(0)
    # UpdateLayeredWindow expects top-down premultiplied BGRA.
    raw = image.convert("RGBa").tobytes("raw", "BGRa", 0, 1)
    bitmap = g.CreateBitmap(width, height, 1, 32, raw)
    old = g.SelectObject(dc, bitmap)
    try:
        blend = (c.c_ubyte * 4)(0, 0, 255, 1)
        if not u.UpdateLayeredWindow(hwnd, 0, c.byref(w.POINT(x, y)),
                                     c.byref(w.SIZE(width, height)), dc,
                                     c.byref(w.POINT()), 0, blend, 2):
            raise c.WinError()
    finally:
        g.SelectObject(dc, old)
        g.DeleteObject(bitmap)
        g.DeleteDC(dc)


def position(options):
    secondary = options["secondary"]
    bar = u.FindWindowW("Shell_SecondaryTrayWnd" if secondary else "Shell_TrayWnd", None)
    r = w.RECT()
    if not u.IsWindowVisible(bar) or not u.GetWindowRect(bar, c.byref(r)):
        return None
    scale = u.GetDpiForWindow(bar) / 96 or 1
    height = min(round(32*scale*options["size"]/100), r.bottom-r.top-2)
    width = round(height*156/32)
    if height < 16 or width > r.right-r.left:
        return None
    left = r.left + round(8*scale)
    right = r.right - round((112 if secondary else 260)*scale) - width
    if right < left:
        return None
    x = left + round((right-left)*options["horizontal"]/1000)
    y = r.top + round((r.bottom-r.top-height)*options["vertical"]/100)
    # Hide when fullscreen apps or auto-hide cover the taskbar.
    hit = u.WindowFromPoint(c.c_int64(((y+height//2) << 32) | ((x-2) & 0xffffffff)))
    if u.GetAncestor(hit, 2) == bar:
        return x, y, width, height


DEFAULTS = dict(enabled=True, secondary=True, size=100, horizontal=1000, vertical=50)


def validated(options):
    for key, limit in (("size", 150), ("horizontal", 1000), ("vertical", 100)):
        if type(options[key]) is not int or not (65 if key == "size" else 0) <= options[key] <= limit:
            raise ValueError("Недопустимый размер или положение плашки")
    if set(options) != set(DEFAULTS) or any(type(options[k]) is not bool for k in ("enabled", "secondary")):
        raise ValueError("Неверные параметры плашки")
    return options


class Panel:
    def __init__(self, directory):
        self.path = Path(directory) / "battery-panel.json"
        self.lock = threading.RLock()
        self.options = dict(DEFAULTS, enabled=not (Path(directory) / "battery-panel.off").exists())
        try:
            self.options = validated(json.loads(self.path.read_text(encoding="utf8")))
        except (OSError, ValueError, TypeError, KeyError):
            pass
        self.stop = threading.Event()
        self.values = (None, None)

    def configure(self, changes):
        with self.lock:
            updated = validated({**self.options, **changes})
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(updated), encoding="utf8")
            tmp.replace(self.path)
            self.options = updated
            return updated

    def toggle(self):
        with self.lock:
            self.configure({"enabled": not self.options["enabled"]})

    def run(self):
        u.SetThreadDpiAwarenessContext(-4)
        # Layered, transparent to input, tool window, no activation.
        hwnd = u.CreateWindowExW(0x080800A8, "STATIC", TITLE, 0x80000000,
                                 0, 0, 0, 0, 0, 0, 0, None)
        if not hwnd:
            return
        msg = w.MSG()
        last = None
        try:
            while not self.stop.is_set():
                while u.PeekMessageW(c.byref(msg), 0, 0, 0, 1):
                    u.TranslateMessage(c.byref(msg))
                    u.DispatchMessageW(c.byref(msg))
                options = self.options
                pos = position(options) if options["enabled"] else None
                values = self.values
                if pos:
                    dark = taskbar_dark()
                    if last != (pos, values, dark):
                        paint(hwnd, *pos[:2], render(*pos[2:], values, dark))
                        last = pos, values, dark
                    u.ShowWindow(hwnd, 8)
                    u.SetWindowPos(hwnd, c.c_void_p(-1), 0, 0, 0, 0, 0x13)
                elif last:
                    u.ShowWindow(hwnd, 0)
                    last = None
                self.stop.wait(0.5)
        finally:
            u.DestroyWindow(hwnd)



