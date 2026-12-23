"""Tray icon: battery of the mouse and headset, headset EQ preset, SC8 "hear yourself".

Runs pystray in its own thread. Device access goes through the server's LOCK, like the web page.
Closing the app window only hides it; "Выход" in the tray menu quits.
"""
import os
import sys
import threading

import pystray
from PIL import Image, ImageDraw

import audio_fx
import fifine_sc8 as sc8
import listen
import mchose_v9 as v9
import mouse_phantom as ms

REFRESH_S = 60


ICON = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "ui", "img", "icon.png")


def _icon_image():
    try:
        return Image.open(ICON).resize((64, 64), Image.LANCZOS)
    except OSError:
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(img).rounded_rectangle((2, 2, 62, 62), radius=14, fill=(124, 92, 255))
        return img


LOW, CRITICAL = 15, 5  # % — tray notification thresholds


def _with_badge(img, color):
    img = img.copy()
    d = ImageDraw.Draw(img)
    d.ellipse((38, 38, 63, 63), fill=color, outline=(255, 255, 255, 255), width=3)
    return img


def mouse_battery():
    """-> (text, percent or None, charging)"""
    try:
        with ms.PhantomProV2() as m:
            if not m.wait_online(1.5):
                return "спит", None, False
            b = m.battery()
            if not b:
                return "на связи", None, False
            text = f"{b['percent']}%" + (" · заряжается" if b.get("charging") else "") + (" · по проводу" if m.wired else "")
            return text, b["percent"], bool(b.get("charging")) or m.wired
    except ms.NotConnected:
        return "не подключена", None, False
    except Exception:  # noqa: BLE001
        return "ошибка чтения", None, False


def headset_battery():
    if not v9.headset_connected():
        return "не подключены", None, False
    try:
        b = v9.headset_battery()
    except Exception:  # noqa: BLE001
        return "ошибка чтения", None, False
    return (f"{b['percent']}%", b["percent"], False) if b else ("нет связи с наушниками", None, False)


class Tray:
    def __init__(self, lock, api, allow_write, on_open, on_quit):
        """api: eq_presets, headset_extra, set_game_mode, set_monitor, monitor_mode, sc8_set, sc8_value, profile_names, active_profile, apply_profile
        (server functions; called with the lock held)."""
        self.lock, self.api = lock, api
        self.set_monitor, self.monitor_mode = api.set_monitor, api.monitor_mode
        self.sc8_set, self.sc8_value = api.sc8_set, api.sc8_value
        self.monitor, self.listen_target, self.listen_to = "off", None, "устройство вывода"
        self.allow_write, self.on_open, self.on_quit = allow_write, on_open, on_quit
        self.mouse = self.headset = "…"
        from battery_panel import Panel
        self.panel = Panel(api.data_dir)
        self.eq = None  # {"enabled", "preset"} or None when the headset effects are unavailable
        self._wake = threading.Event()
        self._alerted = {}  # device -> 0 ok / 1 low warned / 2 critical warned
        self._base_icon = _icon_image()
        self.icon = pystray.Icon("Devices", self._base_icon, "Devices", self._menu())

    # ---------- menu ----------
    def _menu(self):
        item, Menu = pystray.MenuItem, pystray.Menu
        noop = lambda icon, it: None  # noqa: E731
        return Menu(
            item(lambda it: f"Мышь: {self.mouse}", noop, enabled=False),
            item(lambda it: f"Наушники: {self.headset}", noop, enabled=False),
            item("Плашка заряда", lambda icon, it: self.panel.toggle(),
                 checked=lambda it: self.panel.options["enabled"]),
            Menu.SEPARATOR,
            item("Профиль", Menu(self._profile_items), enabled=lambda it: bool(self.api.profile_names())),
            item("Светомузыка", lambda icon, it: threading.Thread(target=self.api.music, args=(not self.api.music(),), daemon=True).start(),
                 checked=lambda it: self.api.music(), enabled=lambda it: self.allow_write),
            item("Эквалайзер наушников", Menu(self._eq_items), enabled=lambda it: self.eq is not None),
            item("Game mode наушников", Menu(self._game_items), enabled=lambda it: v9.headset_connected()),
            item("Слышать себя (микрофон SC8)", Menu(self._monitor_items), enabled=lambda it: sc8.connected()),
            item("Смена голоса (SC8)", Menu(self._voice_items), enabled=lambda it: sc8.connected()),
            Menu.SEPARATOR,
            item("Обновить", lambda icon, it: self._wake.set()),
            item("Открыть Devices", lambda icon, it: self.on_open(), default=True),
            item("Выход", lambda icon, it: self.quit()),
        )

    def _eq_items(self):
        item = pystray.MenuItem
        eq = self.eq or {}
        items = [item(name, self._preset_action(name), radio=True, enabled=self.allow_write,
                      checked=lambda it, n=name: bool(self.eq) and self.eq["enabled"] and self.eq["preset"] == n)
                 for name in self.api.eq_presets()]
        if eq and eq["enabled"] and eq["preset"] is None:
            items.append(item("Свой (из программы)", lambda icon, it: None, radio=True, checked=lambda it: True, enabled=False))
        items += [pystray.Menu.SEPARATOR,
                  item("Выключить эквалайзер", self._eq_off, radio=True, enabled=self.allow_write,
                       checked=lambda it: bool(self.eq) and not self.eq["enabled"])]
        return items

    # ---------- actions ----------
    def _run(self, fn):
        """Device action in a worker thread, so the menu never freezes."""
        def work():
            try:
                with self.lock:
                    fn()
            except Exception as e:  # noqa: BLE001
                self.icon.notify(str(e), "Devices")
            self._wake.set()
        threading.Thread(target=work, daemon=True).start()

    def _preset_action(self, name):
        def act(icon, it):
            def fn():
                with audio_fx.HeadsetFx() as fx:
                    fx.set_eq(self.api.eq_presets()[name], True)
                self.eq = {"enabled": True, "preset": name}
            self._run(fn)
        return act

    def _eq_off(self, icon, it):
        def fn():
            with audio_fx.HeadsetFx() as fx:
                cur = fx.read()
                fx.set_eq(cur["eq"], False)
            self.eq = dict(self.eq or {}, enabled=False)
        self._run(fn)

    def _monitor_items(self):
        item = pystray.MenuItem
        names = [("off", "Выкл"), ("sc8", "В наушниках SC8"), ("device", f"На {self.listen_to}")]
        return [item(t, self._monitor_action(m), radio=True, enabled=self.allow_write,
                     checked=lambda it, m=m: self.monitor == m) for m, t in names]

    def _profile_items(self):
        item = pystray.MenuItem
        cur = self.api.active_profile()
        return [item(name, self._profile_action(name), radio=True, enabled=self.allow_write,
                     checked=lambda it, n=name: cur == n) for name in self.api.profile_names()]

    def _profile_action(self, name):
        def act(icon, it):
            def fn():
                res = self.api.apply_profile(name)
                errs = res.get("errors") or []
                self.icon.notify(("Применён не полностью:\n" + "\n".join(errs))[:250] if errs
                                 else f"Профиль «{name}» применён", "Devices")
            self._run(fn)
        return act

    def _game_items(self):
        item = pystray.MenuItem
        cur = self.api.headset_extra().get("game_mode")
        return [item(name, self._game_action(v), radio=True, enabled=self.allow_write,
                     checked=lambda it, v=v: cur == v) for v, name in v9.GAME_MODES.items()]

    def _game_action(self, mode):
        def act(icon, it):
            self._run(lambda: self.api.set_game_mode(mode))
        return act

    def _voice_items(self):
        item = pystray.MenuItem
        cur = self.sc8_value("voice")
        return [item(name, self._voice_action(v), radio=True, enabled=self.allow_write,
                     checked=lambda it, v=v: cur == v) for v, name in sc8.VOICES.items()]

    def _voice_action(self, value):
        def act(icon, it):
            self._run(lambda: self.sc8_set("voice", value))
        return act

    def _monitor_action(self, mode):
        def act(icon, it):
            def fn():
                self.set_monitor(mode, self.listen_target)
                self.monitor = mode
            self._run(fn)
        return act

    def _read_monitor(self):
        self.monitor = self.monitor_mode()
        try:
            target = listen.get()["target"]
            outs = listen.outputs()
            if not target:  # never chosen: prefer the MCHOSE headset
                target = next((o["id"] for o in outs if "MCHOSE" in o["name"]), "")
            self.listen_target = target
            self.listen_to = next((o["name"] for o in outs if o["id"] == target), "устройство по умолчанию")
        except Exception:  # noqa: BLE001
            self.listen_target, self.listen_to = None, "устройство вывода"

    # ---------- state ----------
    def refresh(self):
        with self.lock:
            self.mouse, mp, mc = mouse_battery()
            self.headset, hp, hc = headset_battery()
            self.panel.values = (hp, mp)
            self._battery_alert("Мышь", mp, mc)
            self._battery_alert("Наушники", hp, hc)
            low = [p for p, c in ((mp, mc), (hp, hc)) if p is not None and not c and p <= LOW]
            self.icon.icon = _with_badge(self._base_icon, (220, 38, 38, 255)) if low else self._base_icon
            try:
                with audio_fx.HeadsetFx() as fx:
                    s = fx.read()
                presets = self.api.eq_presets()
                self.eq = {"enabled": s["eq_enabled"], "preset": next((n for n, v in presets.items() if v == list(s["eq"])), None)}
            except Exception:  # noqa: BLE001 — headset off / not the output device
                self.eq = None
            self._read_monitor()
        self.icon.title = f"Devices\nМышь: {self.mouse}\nНаушники: {self.headset}"[:127]
        self.icon.update_menu()

    def _battery_alert(self, name, percent, charging):
        """Notify once when a battery drops to LOW and again at CRITICAL; re-arm after charging."""
        if percent is None:
            return
        level = 0 if charging or percent > LOW + 5 else (2 if percent <= CRITICAL else (1 if percent <= LOW else None))
        if level is None:
            return
        prev = self._alerted.get(name, 0)
        if level > prev:
            self.icon.notify(f"{name}: осталось {percent}% заряда" + (" — поставь на зарядку" if level == 2 else ""), "Низкий заряд")
        self._alerted[name] = level

    def _loop(self):
        while self.icon is not None:
            try:
                self.refresh()
            except Exception:  # noqa: BLE001
                pass
            self._wake.wait(REFRESH_S)
            self._wake.clear()

    def start(self):
        threading.Thread(target=self.panel.run, daemon=True).start()
        threading.Thread(target=self.icon.run, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()

    def quit(self):
        self.panel.stop.set()
        self.icon.stop()
        self.on_quit()
