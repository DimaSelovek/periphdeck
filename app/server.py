"""One app for all devices. Works fully offline: a local server on 127.0.0.1 shown in its own window.

    python server.py               # app window, changing settings allowed
    python server.py --read-only   # only shows settings, refuses every write
    python server.py --browser     # open in the default browser instead of an app window
"""
import json
import os
import socket
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FROZEN = getattr(sys, "frozen", False)
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import keyboard_wakizashi as kb
import mouse_phantom as ms
import fifine_sc8 as sc8
import mchose_v9 as v9
import types

import audio_fx
import autostart
import listen
import profiles
import sleep_sync
import music_light
from hidwin import list_paths

HOST, PORT = "127.0.0.1", 8765
DATA_DIR = os.path.join(os.environ.get("APPDATA", HERE), "Devices") if FROZEN else HERE
STATE_FILE = os.path.join(DATA_DIR, "state.json")
ALLOW_WRITE = "--read-only" not in sys.argv
LOCK = threading.Lock()  # one device transaction at a time


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"keyboard_light": dict(kb.DEFAULT_LIGHT), "keyboard_light_source": "default"}


def save_state(st):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"  # atomic: background readers never see a half-written file
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_FILE)


def mouse_info():
    try:
        with ms.PhantomProV2() as m:
            if not m.wait_online(2.5):
                return {"status": "asleep", "name": ms.NAME}
            return {"status": "ok", "name": ms.NAME, "wired": m.wired, "battery": m.battery(), "state": m.read_state(),
                    "button_actions": ms.button_actions()}
    except ms.NotConnected:
        return {"status": "absent", "name": ms.NAME}
    except Exception as e:  # noqa: BLE001 — shown in the UI
        return {"status": "error", "name": ms.NAME, "error": str(e)}


def keyboard_info():
    st = load_state()
    try:
        with kb.Wakizashi() as k:
            k.status()
        return {"status": "ok", "name": kb.NAME, "light": st["keyboard_light"],
                "light_source": st.get("keyboard_light_source", "default"),
                "custom": st.get("keyboard_custom", {}),
                "keys": st.get("keyboard_keys", {}), "macros": st.get("keyboard_macros", []),
                "media": {str(u): n for u, n in kb.MEDIA.items()}, "macro_events_max": kb.MACRO_EVENTS,
                "default": kb.DEFAULT_LIGHT, "custom_mode": kb.CUSTOM_MODE,
                "brightness_max": kb.BRIGHTNESS_MAX, "speed_max": kb.SPEED_MAX,
                "modes": [{"code": c, "name": n, "reactive": r, "color": col} for c, (n, r, col) in kb.MODES.items()]}
    except kb.NotConnected:
        return {"status": "absent", "name": kb.NAME}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "name": kb.NAME, "error": str(e)}


def other_devices():
    return [
        {"name": "fifine SC8", "connected": bool(list_paths("vid_3142&pid_0c88"))},
        {"name": "MCHOSE V9 Turbo+", "connected": bool(list_paths("vid_3837&pid_600a"))},
    ]


def headset_info():
    try:
        with v9.Dock() as d:
            dock = d.read()
    except v9.NotConnected:
        return {"status": "absent", "name": v9.NAME}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "name": v9.NAME, "error": str(e)}
    try:
        with audio_fx.HeadsetFx() as fx:
            sound = fx.read()
    except Exception as e:  # noqa: BLE001 — headset off / not the active audio device
        sound = {"error": str(e)}
    try:
        battery = v9.headset_battery()
    except Exception:  # noqa: BLE001
        battery = None
    return {"status": "ok", "name": v9.NAME, "headset": v9.headset_connected(), "dock": dock, "battery": battery,
            "extra": load_state().get("headset_extra", {}),
            "light_modes": v9.LIGHT_MODES, "brightness_max": v9.BRIGHTNESS_MAX, "sound": sound,
            "eq_range": [audio_fx.EQ_MIN, audio_fx.EQ_MAX], "eq_presets": audio_fx.EQ_PRESETS}


def sc8_info():
    if not sc8.connected():
        return {"status": "absent", "name": sc8.NAME}
    try:
        lst, outs = listen.get(), listen.outputs()
    except Exception as e:  # noqa: BLE001
        lst, outs = {"error": str(e)}, []
    st = load_state()
    return {"status": "ok", "name": sc8.NAME, "values": st.get("sc8", {}), "listen": lst, "outputs": outs,
            "custom_eq": st.get("sc8_eq", {}), "custom_eq_range": [sc8.EQ_MIN, sc8.EQ_MAX], "led": st.get("sc8_led") if st.get("sc8_led_active") else None,
            "led_brightness": st.get("sc8_led_brightness", 100),
            "commands": {k: {"label": v[1], "kind": v[2]} for k, v in sc8.COMMANDS.items()},
            "voices": sc8.VOICES, "eq_presets": sc8.EQ_PRESETS, "light_modes": sc8.LIGHT_MODES}


def hex_color(s):
    if not (isinstance(s, str) and len(s) == 7 and s[0] == "#"):
        raise ValueError("цвет в формате #rrggbb")
    return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)


def do_write(path, body):
    if path == "/api/mouse/polling":
        with ms.PhantomProV2() as m:
            m.wait_online(3) or _asleep()
            m.set_polling(int(body["hz"]))
    elif path == "/api/mouse/dpi":
        with ms.PhantomProV2() as m:
            m.wait_online(3) or _asleep()
            m.set_dpi("all" if body["stage"] == "all" else int(body["stage"]), int(body["dpi"]))
    elif path == "/api/mouse/stage":
        with ms.PhantomProV2() as m:
            m.wait_online(3) or _asleep()
            m.set_active_stage(int(body["stage"]))
    elif path == "/api/mouse/dpi_color":
        with ms.PhantomProV2() as m:
            m.wait_online(3) or _asleep()
            m.set_dpi_color(int(body["stage"]), hex_color(body["color"]))
    elif path == "/api/mouse/light":
        with ms.PhantomProV2() as m:
            m.wait_online(3) or _asleep()
            m.set_light(int(body["mode"]), hex_color(body["color"]))
    elif path == "/api/mouse/button":
        with ms.PhantomProV2() as m:
            m.wait_online(3) or _asleep()
            m.set_button(int(body["slot"]), str(body["code"]))
    elif path == "/api/keyboard/light":
        light = {"mode": int(body["mode"]), "color": body["color"], "multicolor": bool(body["multicolor"]),
                 "brightness": int(body["brightness"]), "speed": int(body["speed"])}
        hex_color(light["color"])
        with kb.Wakizashi() as k:
            k.set_light(**light)
        st = load_state()
        st["keyboard_light"], st["keyboard_light_source"] = light, "app"
        save_state(st)
    elif path == "/api/headset/dock":
        hex_color(body["color"])
        with v9.Dock() as d:
            d.set_light(bool(body["on"]), int(body["mode"]), int(body["brightness"]), body["color"])
    elif path == "/api/headset/sound":
        with audio_fx.HeadsetFx() as fx:
            if "eq" in body:
                fx.set_eq(list(body["eq"]), bool(body.get("eq_enabled", True)))
            if "surround" in body:
                fx.set_surround(bool(body["surround"]))
    elif path == "/api/sc8/set":
        sc8_set(str(body["key"]), int(body["value"]))
    elif path == "/api/headset/extra":
        st = load_state()
        extra = st.setdefault("headset_extra", {})
        if "game_mode" in body:
            v9.set_game_mode(int(body["game_mode"]))
            extra["game_mode"] = int(body["game_mode"])
        save_state(st)
    elif path == "/api/sc8/eq":
        channel, gains = str(body["channel"]), [int(g) for g in body["gains"]]
        with sc8.SC8() as d:
            d.set_custom_eq(gains, channel)
        st = load_state()
        st.setdefault("sc8_eq", {})[channel] = gains
        save_state(st)
    elif path == "/api/sc8/led":  # custom colour and/or its brightness (0..100 %); kept alive by sc8_led_keeper
        st = load_state()
        color = body.get("color") or st.get("sc8_led") or "#ffffff"
        bright = int(body.get("brightness", st.get("sc8_led_brightness", 100)))
        if not 0 <= bright <= 100:
            raise ValueError("яркость 0..100")
        rgb = tuple(round(c * bright / 100) for c in hex_color(color))
        with sc8.SC8() as d:
            d.set_led_color(rgb)
        st["sc8_led"], st["sc8_led_active"], st["sc8_led_brightness"] = color, True, bright
        SC8_OVERRIDE[0] = False  # the user's colour wins over the music visualizer
        save_state(st)
    elif path == "/api/headset/eq_preset":  # save / delete a user EQ preset
        name = str(body["name"]).strip()[:30]
        st = load_state()
        user = st.setdefault("eq_presets", {})
        if body.get("delete"):
            user.pop(name, None)
        else:
            if not name:
                raise ValueError("введи название пресета")
            if name in audio_fx.EQ_PRESETS:
                raise ValueError("так называется встроенный пресет")
            gains = [int(g) for g in body["gains"]]
            if len(gains) != audio_fx.EQ_BANDS or any(not audio_fx.EQ_MIN <= g <= audio_fx.EQ_MAX for g in gains):
                raise ValueError("неверные полосы")
            user[name] = gains
        save_state(st)
    elif path == "/api/sc8/monitor":
        set_monitor(str(body["mode"]), body.get("target"))
    elif path == "/api/profiles/save":
        name = str(body["name"]).strip()[:40]
        if not name:
            raise ValueError("введи название профиля")
        prof, notes = profiles.capture(load_state(), monitor_mode)
        st = load_state()
        st.setdefault("profiles", {})[name] = prof
        st["active_profile"] = name
        save_state(st)
        return {"notes": notes}
    elif path == "/api/profiles/apply":
        return apply_profile(str(body["name"]))
    elif path == "/api/profiles/delete":
        st = load_state()
        st.get("profiles", {}).pop(str(body["name"]), None)
        if st.get("active_profile") == body["name"]:
            st.pop("active_profile")
        save_state(st)
    elif path == "/api/music":
        threading.Thread(target=music, args=(bool(body["on"]),), daemon=True).start()  # stop restores (slow)
    elif path == "/api/light/sync":
        return light_sync(str(body["mode"]), str(body.get("color", "#ffffff")))
    elif path == "/api/profiles/export":
        st = load_state()
        if not st.get("profiles"):
            raise ValueError("нет профилей для экспорта")
        file = file_dialog(save=True)
        if not file:
            return {"cancelled": True}
        with open(file, "w", encoding="utf-8") as f:
            json.dump({"devices_profiles": 1, "profiles": st["profiles"], "eq_presets": st.get("eq_presets", {})},
                      f, ensure_ascii=False, indent=2)
        return {"file": file}
    elif path == "/api/profiles/import":
        file = file_dialog(save=False)
        if not file:
            return {"cancelled": True}
        with open(file, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("profiles"), dict):
            raise ValueError("это не файл профилей Devices")
        st = load_state()
        st.setdefault("profiles", {}).update({str(k)[:40]: v for k, v in data["profiles"].items() if isinstance(v, dict)})
        st.setdefault("eq_presets", {}).update({str(k)[:30]: v for k, v in data.get("eq_presets", {}).items()
                                                if isinstance(v, list) and len(v) == audio_fx.EQ_BANDS})
        save_state(st)
        return {"imported": len(data["profiles"])}
    elif path == "/api/app/panel":
        tray = APP.get("tray")
        if not tray:
            raise ValueError("Для плашки запустите Devices с треем")
        options = tray.panel.configure(body)
        tray.icon.update_menu()
        return {"panel": options}
    elif path == "/api/app/settings":
        st = load_state()
        if "sleep_lights" in body:
            st["sleep_lights"] = bool(body["sleep_lights"])
            save_state(st)
        if "start_hidden" in body:
            st["start_hidden"] = bool(body["start_hidden"])
            save_state(st)
        if "autostart" in body:
            autostart.set(bool(body["autostart"]), st.get("start_hidden", True))
        elif autostart.enabled():  # refresh the command line (start_hidden changed)
            autostart.set(True, st.get("start_hidden", True))
    elif path == "/api/keyboard/keys":  # {keys: {key_index: action}, macros?: [{name, events: [[code, down, delay]]}]}
        keys = {str(int(i)): dict(a) for i, a in dict(body.get("keys", {})).items() if a.get("type") != "default"}
        st = load_state()
        macros = body["macros"] if "macros" in body else st.get("keyboard_macros", [])
        macros = [{"name": str(m.get("name", ""))[:30] or f"Макрос {n + 1}",
                   "events": [[int(c) & 0xFF, bool(d), max(1, min(0xFFFF, int(t)))] for c, d, t in m["events"]]}
                  for n, m in enumerate(macros)]
        cells = {}
        for i, a in keys.items():
            if a.get("type") == "macro" and not 0 <= int(a.get("index", -1)) < len(macros):
                raise ValueError("клавиша ссылается на несуществующий макрос")
            cells[int(i)] = kb.cell_of(a)
        with kb.Wakizashi() as k:
            if "macros" in body:
                k.set_macros([m["events"] for m in macros])
            k.set_keymap(cells)
        st["keyboard_keys"], st["keyboard_macros"] = keys, macros
        save_state(st)
    elif path == "/api/keyboard/custom":
        colors = {str(int(i)): c for i, c in dict(body["colors"]).items()}
        brightness = int(body["brightness"])
        with kb.Wakizashi() as k:
            k.set_custom(colors, brightness)
        st = load_state()
        st["keyboard_custom"] = colors
        st["keyboard_light"] = dict(st["keyboard_light"], mode=kb.CUSTOM_MODE, brightness=brightness)
        st["keyboard_light_source"] = "app"
        save_state(st)
    else:
        raise KeyError(path)


SC8_DIM = [1.0]  # extra multiplier for the SC8 custom colour, faded by sleep_sync
SC8_OVERRIDE = [False]  # True while music_light drives the SC8 LEDs
MUSIC = []  # [music_light.MusicLight] once created


def music(on=None):
    """Music-reactive lighting on/off (None = just report). Remembered in state.json."""
    if not MUSIC:
        MUSIC.append(music_light.MusicLight(LOCK, load_state, SC8_OVERRIDE))
    if on is not None:
        st = load_state()
        st["music_light"] = bool(on)
        save_state(st)
        (MUSIC[0].start if on else MUSIC[0].stop)()
    return MUSIC[0].running


def sc8_led_keeper():
    """The SC8 drops a custom colour after ~1 s and returns to its effect (fifine Genie streams the colour at
    15 fps), so while a custom colour is chosen it is re-sent here several times a second. Own HID handle,
    no LOCK: single short output reports."""
    import time
    dev = None
    while True:
        st = load_state()
        color = st.get("sc8_led") if st.get("sc8_led_active") and not SC8_OVERRIDE[0] else None
        if not color:
            if dev:
                dev.close()
                dev = None
            time.sleep(1)
            continue
        try:
            if dev is None:
                dev = sc8.SC8()
            base = max(0, min(100, int(st.get("sc8_led_brightness", 100)))) / 100
            for _ in range(10):  # re-read the state every ~2 s
                k = base * SC8_DIM[0]  # SC8_DIM changes during a sleep fade
                dev.set_led_color(tuple(round(c * k) for c in hex_color(color)))
                time.sleep(0.2)
        except Exception:  # noqa: BLE001 — card unplugged etc.
            if dev:
                try:
                    dev.close()
                except Exception:  # noqa: BLE001
                    pass
            dev = None
            time.sleep(2)


def sc8_set(key, value):
    """One SC8 setting, remembered in state.json (the card can't report it). Caller holds LOCK."""
    if key in ("light", "lightOn"):
        SC8_OVERRIDE[0] = False  # the user's choice wins over the music visualizer
    with sc8.SC8() as d:
        d.set(key, value)
    st = load_state()
    vals = st.setdefault("sc8", {})
    vals[key] = value
    if key == "light" or (key == "lightOn" and value == 0):  # an effect / light off replaces the custom colour
        st["sc8_led_active"] = False
    if key == "voice":  # the SC8 switches its own monitor on with a voice effect
        vals["monitor"] = 1
    save_state(st)


def eq_presets():
    """Built-in headset EQ presets followed by the user's own."""
    return dict(audio_fx.EQ_PRESETS, **load_state().get("eq_presets", {}))


def sc8_value(key):
    return load_state().get("sc8", {}).get(key)


def light_sync(mode, color):
    """One lighting look on every device: 'static' (color), 'rainbow' or 'off'. Caller holds LOCK."""
    if mode not in ("static", "rainbow", "off"):
        raise ValueError("режим: static, rainbow или off")
    hex_color(color)
    done, errors = [], []

    def step(name, fn):
        try:
            fn()
            done.append(name)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")

    kl = dict(load_state().get("keyboard_light", kb.DEFAULT_LIGHT))
    kl.update({"static": {"mode": 0x01, "color": color, "multicolor": False},
               "rainbow": {"mode": 0x0B, "multicolor": True},
               "off": {"mode": 0x00}}[mode])
    kl["brightness"] = max(1, int(kl.get("brightness", kb.BRIGHTNESS_MAX)))  # "off" darkens via the mode, keep the level
    step("клавиатура", lambda: do_write("/api/keyboard/light", kl))
    step("мышь", lambda: do_write("/api/mouse/light", {"mode": {"static": 2, "rainbow": 1, "off": 0}[mode], "color": color}))

    def dock():
        with v9.Dock() as d:
            cur = d.read()
        do_write("/api/headset/dock", {"on": mode != "off", "mode": 4 if mode == "rainbow" else 0,
                                       "brightness": cur["brightness"] or 3, "color": color if mode == "static" else cur["color"]})
    step("док наушников", dock)

    def card():
        sc8_set("lightOn", 0 if mode == "off" else 1)
        if mode == "rainbow":  # back to the card's own effect
            st = load_state()
            st["sc8_led_active"] = False
            save_state(st)
        if mode == "static":
            do_write("/api/sc8/led", {"color": color})
    if sc8.connected():
        step("SC8", card)
    return {"applied": done, "errors": errors}


def file_dialog(save):
    """Native save/open dialog of the app window -> path or None."""
    win = APP.get("window")
    if win is None:
        raise ValueError("экспорт и импорт работают только в окне программы")
    import webview
    kind = webview.FileDialog.SAVE if save else webview.FileDialog.OPEN
    res = win.create_file_dialog(kind, save_filename="Devices-профили.json", file_types=("Профили Devices (*.json)",))
    if isinstance(res, (list, tuple)):
        res = res[0] if res else None
    return res or None


def apply_profile(name):
    """Caller holds LOCK."""
    prof = load_state().get("profiles", {}).get(name)
    if prof is None:
        raise ValueError("нет такого профиля")
    res = profiles.apply(prof, do_write)
    st = load_state()
    st["active_profile"] = name
    save_state(st)
    return res


def profile_names():
    return list(load_state().get("profiles", {}))


def active_profile():
    return load_state().get("active_profile")


def app_info():
    st = load_state()
    return {"profiles": [{"name": n, "saved": p.get("saved"), "devices": [profiles.DEVICE_NAMES[k] for k in profiles.DEVICE_NAMES if k in p]}
                         for n, p in st.get("profiles", {}).items()],
            "active_profile": st.get("active_profile"),
            "panel": APP["tray"].panel.options if APP.get("tray") else None,
            "autostart": autostart.enabled(), "start_hidden": st.get("start_hidden", True),
            "sleep_lights": st.get("sleep_lights", True), "music_light": bool(st.get("music_light"))}


def set_monitor(mode, target=None):
    """'off' | 'sc8' (card's own monitor) | 'device' (Windows Listen to an output device). Caller holds LOCK."""
    if mode not in ("off", "sc8", "device"):
        raise ValueError("режим: off, sc8 или device")
    if mode != "device":
        try:
            listen.set_listen(False)
        except listen.Unavailable:
            pass
    hw = 1 if mode == "sc8" else 0
    with sc8.SC8() as d:
        d.set("monitor", hw)
    st = load_state()
    st.setdefault("sc8", {})["monitor"] = hw
    save_state(st)
    if mode == "device":
        listen.set_listen(True, target if isinstance(target, str) else None)


def monitor_mode():
    try:
        if listen.get()["on"]:
            return "device"
    except Exception:  # noqa: BLE001
        pass
    return "sc8" if load_state().get("sc8", {}).get("monitor") == 1 else "off"


def _asleep():
    raise ms.MouseAsleep("мышь спит — пошевели ей и повтори")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if sys.stderr:  # None in a windowed exe
            sys.stderr.write("%s\n" % (fmt % args))

    def _json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        static = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
                  "/layout-87k.json": ("layout-87k.json", "application/json; charset=utf-8")}
        for img in ("keyboard", "mouse", "headset", "soundcard"):
            static[f"/img/{img}.svg"] = (f"img/{img}.svg", "image/svg+xml")
        static["/img/icon.png"] = ("img/icon.png", "image/png")
        static["/expressive.css"] = ("expressive.css", "text/css; charset=utf-8")
        static["/Roboto.ttf"] = ("Roboto.ttf", "font/ttf")
        static["/Roboto-OFL.txt"] = ("Roboto-OFL.txt", "text/plain; charset=utf-8")
        if self.path in static:
            name, ctype = static[self.path]
            with open(os.path.join(HERE, "ui", *name.split("/")), "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            if name.startswith("img/"):
                self.send_header("Cache-Control", "max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/app/panel" and APP.get("tray"):
            self._json(200, APP["tray"].panel.options)
        elif self.path == "/api/devices":
            with LOCK:
                self._json(200, {"allow_write": ALLOW_WRITE, "mouse": mouse_info(),
                                 "keyboard": keyboard_info(), "others": other_devices(),
                                 "sc8": sc8_info(), "headset": headset_info(), "app": app_info(),
                                 "eq_presets": eq_presets(), "custom_eq_presets": list(load_state().get("eq_presets", {}))})
        elif self.path == "/api/keyboard/leds":
            try:
                with LOCK, kb.Wakizashi() as k:
                    leds = k.led_frame()
                self._json(200, {i: "#%02x%02x%02x" % v for i, v in leds.items()})
            except Exception as e:  # noqa: BLE001
                self._json(503, {"error": str(e)})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        # only same-origin requests from our own page
        origin = self.headers.get("Origin", "")
        if origin and origin not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"):
            return self._json(403, {"error": "чужой источник"})
        if self.path == "/api/app/show":
            if APP["show"]:
                APP["show"]()
            return self._json(200 if APP["show"] else 409, {"ok": bool(APP["show"])})
        if not ALLOW_WRITE:
            return self._json(403, {"error": "запись выключена (запущено с --read-only)"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.path in ("/api/profiles/export", "/api/profiles/import", "/api/app/panel"):
                res = do_write(self.path, body)
            else:
                with LOCK:
                    res = do_write(self.path, body)
            self._json(200, dict({"ok": True}, **(res or {})))
        except KeyError as e:
            self._json(404 if str(e).strip("'").startswith("/") else 400, {"error": f"нет поля {e}"})
        except (ValueError, ms.MouseAsleep) as e:
            self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": str(e)})


def port_busy():
    with socket.socket() as s:
        return s.connect_ex((HOST, PORT)) == 0


APP = {"show": None}  # set by main(): brings the running app to front (used by a second launch)


def show_window(url, tray=None):
    """Native window via WebView2; blocks until the app quits. Returns False if unavailable.
    With a tray, closing the window only hides it."""
    try:
        import webview
    except ImportError:
        return False
    hidden = bool(tray) and "--tray" in sys.argv  # autostart: stay in the tray until opened
    win = webview.create_window("Devices", url, width=1180, height=860, min_size=(480, 520), background_color="#f3f4f6",
                                hidden=hidden)
    quitting = threading.Event()

    def on_closing():
        if tray and not quitting.is_set():
            win.hide()
            return False  # cancel the close, stay in the tray
        return None

    def show():
        win.show()
        win.restore()

    def quit_app():
        quitting.set()
        win.destroy()

    win.events.closing += on_closing
    APP["show"], APP["window"] = show, win
    if tray:
        tray.on_open, tray.on_quit = show, quit_app
        tray.start()
    os.makedirs(DATA_DIR, exist_ok=True)
    # persistent profile so the page's localStorage (theme choice) survives restarts
    webview.start(private_mode=False, storage_path=os.path.join(DATA_DIR, "webview"))  # blocks until destroyed
    return True


def show_running():
    """Ask an already running Devices to show its window."""
    import urllib.request
    try:
        req = urllib.request.Request(f"http://{HOST}:{PORT}/api/app/show", data=b"{}", method="POST")
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except OSError:
        return False


def make_tray():
    try:
        import tray
    except ImportError:  # pystray / Pillow not installed
        return None
    api = types.SimpleNamespace(data_dir=DATA_DIR, eq_presets=eq_presets, headset_extra=lambda: load_state().get("headset_extra", {}),
                                set_game_mode=lambda m: do_write("/api/headset/extra", {"game_mode": m}), set_monitor=set_monitor, monitor_mode=monitor_mode, sc8_set=sc8_set, sc8_value=sc8_value,
                                profile_names=profile_names, music=music, active_profile=active_profile, apply_profile=apply_profile)
    return tray.Tray(LOCK, api, ALLOW_WRITE, on_open=lambda: None, on_quit=lambda: None)


def main():
    url = f"http://{HOST}:{PORT}/"
    if port_busy():  # already running: bring it to front
        if "--no-browser" not in sys.argv and "--tray" not in sys.argv and not show_running() and not show_window(url):
            webbrowser.open(url)
        return
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    threading.Thread(target=sc8_led_keeper, daemon=True).start()
    sleep_sync.SleepSync(LOCK, load_state, save_state, SC8_DIM).start()
    if load_state().get("music_light"):
        threading.Thread(target=music, args=(True,), daemon=True).start()
    if FROZEN and autostart.enabled():  # keep the Run entry pointing at this exe (it may have been moved)
        autostart.set(True, load_state().get("start_hidden", True))
    if sys.stdout:
        print(f"Devices: {url}  (запись {'включена' if ALLOW_WRITE else 'выключена'})")
    if "--no-browser" in sys.argv:
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tray = make_tray()
    APP["tray"] = tray
    if "--browser" in sys.argv or not show_window(url, tray):
        done = threading.Event()
        APP["show"] = lambda: webbrowser.open(url)
        if tray:
            tray.on_open, tray.on_quit = APP["show"], done.set
            tray.start()
        webbrowser.open(url)
        try:
            done.wait()
        except KeyboardInterrupt:
            pass
    srv.shutdown()


if __name__ == "__main__":
    main()
