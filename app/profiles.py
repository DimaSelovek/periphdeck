"""Profiles: a snapshot of every device's settings that can be applied back in one go.

Stored in state.json["profiles"][name]. A device that is off/asleep when saving is left out of the
profile; when applying, a device that is unavailable is reported and the rest is applied anyway.
"""
import time

import audio_fx
import fifine_sc8 as sc8
import keyboard_wakizashi as kb
import listen
import mchose_v9 as v9
import mouse_phantom as ms

DEVICE_NAMES = {"mouse": "мышь", "keyboard": "клавиатура", "headset": "наушники", "soundcard": "SC8"}


def _rgb(s):
    return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)


def capture(state, monitor_mode):
    """-> (profile, [notes about what was left out])"""
    prof, notes = {"saved": time.strftime("%Y-%m-%d %H:%M")}, []
    try:
        with ms.PhantomProV2() as m:
            if m.wait_online(2.5):
                s = m.read_state()
                prof["mouse"] = {"polling_hz": s["polling_hz"], "dpi_stages": s["dpi_stages"],
                                 "active_stage": s["active_stage"],
                                 "buttons": [b["code"] for b in s["buttons"]],
                                 "light": {"mode": s["light"]["mode"], "color": s["light"]["color"]}}
            else:
                notes.append("мышь спит — её настройки не сохранены")
    except ms.NotConnected:
        notes.append("мышь не подключена")
    except Exception as e:  # noqa: BLE001
        notes.append(f"мышь: {e}")

    prof["keyboard"] = {"light": dict(state.get("keyboard_light", kb.DEFAULT_LIGHT)),
                        "custom": dict(state.get("keyboard_custom", {})),
                        "keys": dict(state.get("keyboard_keys", {})), "macros": list(state.get("keyboard_macros", []))}

    headset = {}
    try:
        with v9.Dock() as d:
            dock = d.read()
        headset["dock"] = {k: dock[k] for k in ("on", "mode", "brightness", "color")}
    except Exception:  # noqa: BLE001
        notes.append("док наушников недоступен")
    try:
        with audio_fx.HeadsetFx() as fx:
            headset["sound"] = fx.read()
    except Exception:  # noqa: BLE001
        notes.append("звук наушников недоступен (наушники выключены?)")
    if state.get("headset_extra", {}).get("game_mode"):
        headset["game_mode"] = state["headset_extra"]["game_mode"]
    if headset:
        prof["headset"] = headset

    vals = {k: v for k, v in state.get("sc8", {}).items() if k != "monitor"}
    if vals or sc8.connected():
        mon = {"mode": monitor_mode()}
        try:
            mon["target"] = listen.get()["target"]
        except Exception:  # noqa: BLE001
            pass
        prof["soundcard"] = {"values": vals, "monitor": mon, "custom_eq": dict(state.get("sc8_eq", {})), "led": state.get("sc8_led") if state.get("sc8_led_active") else None,
                             "led_brightness": state.get("sc8_led_brightness", 100)}
    return prof, notes


def _apply_mouse(p):
    with ms.PhantomProV2() as m:
        if not m.wait_online(3):
            raise ms.MouseAsleep("мышь спит")
        cur = m.read_state()
        if p.get("polling_hz") in (1000, 500) and p["polling_hz"] != cur["polling_hz"]:
            m.set_polling(p["polling_hz"])
        have = cur["dpi_stages"]
        for i, st in enumerate(p.get("dpi_stages", [])[:len(have)]):
            if st["dpi"] != have[i]["dpi"]:
                m.set_dpi(i, st["dpi"])
            if st["color"] != have[i]["color"]:
                m.set_dpi_color(i, _rgb(st["color"]))
        if p.get("active_stage") is not None and p["active_stage"] < len(have):
            m.set_active_stage(p["active_stage"])
        for i, code in enumerate(p.get("buttons", [])):
            if i in ms.EDITABLE_SLOTS and i < len(cur["buttons"]) and code != cur["buttons"][i]["code"]:
                if code in ms.button_actions():
                    m.set_button(i, code)
        light = p.get("light")
        if light and (light["mode"] != cur["light"]["mode"] or light["color"] != cur["light"]["color"]):
            m.set_light(light["mode"], _rgb(light["color"]))


def apply(prof, write):
    """write(path, body) = server.do_write (caller holds the lock). -> {'applied': [...], 'errors': [...]}"""
    applied, errors = [], []

    def step(dev, fn):
        try:
            fn()
            applied.append(DEVICE_NAMES[dev])
        except Exception as e:  # noqa: BLE001
            errors.append(f"{DEVICE_NAMES[dev]}: {e}")

    if "mouse" in prof:
        step("mouse", lambda: _apply_mouse(prof["mouse"]))

    if "keyboard" in prof:
        def keyboard():
            light = prof["keyboard"]["light"]
            if light["mode"] == kb.CUSTOM_MODE:
                write("/api/keyboard/custom", {"colors": prof["keyboard"]["custom"], "brightness": light["brightness"]})
            else:
                write("/api/keyboard/light", light)
            if "keys" in prof["keyboard"]:
                write("/api/keyboard/keys", {"keys": prof["keyboard"]["keys"], "macros": prof["keyboard"].get("macros", [])})
        step("keyboard", keyboard)

    if "headset" in prof:
        def headset():
            h = prof["headset"]
            if "dock" in h:
                write("/api/headset/dock", h["dock"])
            if h.get("game_mode"):
                write("/api/headset/extra", {"game_mode": h["game_mode"]})
            if "sound" in h:
                s = h["sound"]
                write("/api/headset/sound", {"eq": s["eq"], "eq_enabled": s["eq_enabled"], "surround": s["surround"]})
        step("headset", headset)

    if "soundcard" in prof:
        def soundcard():
            sc = prof["soundcard"]
            vals = sc.get("values", {})
            for k in sorted(vals, key=lambda k: k == "voice"):  # voice last: it turns the card's monitor on
                write("/api/sc8/set", {"key": k, "value": vals[k]})
            for ch, gains in (sc.get("custom_eq") or {}).items():
                write("/api/sc8/eq", {"channel": ch, "gains": gains})
            if sc.get("led"):
                write("/api/sc8/led", {"color": sc["led"], "brightness": sc.get("led_brightness", 100)})
            mon = sc.get("monitor")
            if mon:
                write("/api/sc8/monitor", mon)
        step("soundcard", soundcard)
    return {"applied": applied, "errors": errors}
