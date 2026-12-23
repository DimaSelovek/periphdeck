"""Lights follow the mouse: when the mouse falls asleep (and nobody is typing), keyboard, headset dock and SC8
lighting fade out; on any input they fade back to what they were.

Mouse sleep = the dongle reports the mouse offline (cmd 0x03), checked only after IDLE_S without any input
(Windows GetLastInputInfo), so typing with the mouse asleep keeps the lights on. A wired mouse never sleeps.
What was on before the fade is kept in state.json["lights_dimmed"], so it is restored even after a restart.
"""
import ctypes
import threading
import time

import fifine_sc8 as sc8
import keyboard_wakizashi as kb
import mchose_v9 as v9
import mouse_phantom as ms

IDLE_S = 30      # no input for this long before the mouse is asked
POLL_S = 5
STEPS = 10       # fade steps
STEP_S = 0.18


class _LII(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    lii = _LII(ctypes.sizeof(_LII), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0


def mouse_asleep():
    try:
        with ms.PhantomProV2() as m:
            return not m.wired and not m.mouse_online()
    except ms.NotConnected:
        return False


class SleepSync:
    def __init__(self, lock, load_state, save_state, sc8_dim):
        """sc8_dim: one-item list, multiplier for the SC8 custom colour (read by the server's colour keeper)."""
        self.lock, self.load_state, self.save_state, self.sc8_dim = lock, load_state, save_state, sc8_dim

    # ---------- what is lit now ----------
    def _snapshot(self):
        st = self.load_state()
        snap = {}
        kl = st.get("keyboard_light")
        if kl and kl.get("mode") != 0x00 and kl.get("brightness", 0) > 0:
            snap["keyboard"] = dict(kl)
        try:
            with v9.Dock() as d:
                dock = d.read()
            if dock["on"]:
                snap["dock"] = {k: dock[k] for k in ("on", "mode", "brightness", "color")}
        except Exception:  # noqa: BLE001
            pass
        if sc8.connected():
            if st.get("sc8_led_active"):
                snap["sc8"] = "color"
            elif st.get("sc8", {}).get("lightOn", 1):
                snap["sc8"] = "effect"
        return snap

    # ---------- fading ----------
    def _kb_level(self, k, kl, level):
        if kl["mode"] == kb.CUSTOM_MODE:
            k._write_light_block(kb.CUSTOM_MODE, (0, 0, 0), False, level, 0)
        else:
            k._write_light_block(kl["mode"], kb.parse_color(kl["color"]), kl["multicolor"], level, kl["speed"])

    def _fade(self, snap, up):
        kl, dock = snap.get("keyboard"), snap.get("dock")
        for i in range(1, STEPS + 1):
            f = i / STEPS if up else 1 - i / STEPS
            with self.lock:
                if kl:
                    try:
                        with kb.Wakizashi() as k:
                            self._kb_level(k, kl, round(kl["brightness"] * f))
                    except Exception:  # noqa: BLE001
                        kl = None
                if dock and i % 2 == 0:  # dock has only 5 levels
                    try:
                        with v9.Dock() as d:
                            d.set_light(True, dock["mode"], round(dock["brightness"] * f), dock["color"])
                    except Exception:  # noqa: BLE001
                        dock = None
                if snap.get("sc8") == "color":
                    self.sc8_dim[0] = f
            time.sleep(STEP_S)

    def dim(self):
        with self.lock:
            snap = self._snapshot()
        if not snap:
            return
        st = self.load_state()
        st["lights_dimmed"] = snap
        self.save_state(st)
        self._fade(snap, up=False)
        with self.lock:
            if "dock" in snap:
                try:
                    with v9.Dock() as d:
                        d.set_light(False, snap["dock"]["mode"], snap["dock"]["brightness"], snap["dock"]["color"])
                except Exception:  # noqa: BLE001
                    pass
            if snap.get("sc8") == "effect":
                try:
                    with sc8.SC8() as d:
                        d.set("lightOn", 0)
                except Exception:  # noqa: BLE001
                    pass

    def wake(self):
        snap = self.load_state().get("lights_dimmed")
        if not snap:
            return
        with self.lock:
            if snap.get("sc8") == "effect":
                try:
                    with sc8.SC8() as d:
                        d.set("lightOn", 1)
                except Exception:  # noqa: BLE001
                    pass
        self._fade(snap, up=True)
        with self.lock:  # exact restore at the end
            st = self.load_state()
            kl = snap.get("keyboard")
            try:
                if kl and kl["mode"] == kb.CUSTOM_MODE:
                    with kb.Wakizashi() as k:
                        k.set_custom(st.get("keyboard_custom", {}), kl["brightness"])
                elif kl:
                    with kb.Wakizashi() as k:
                        k.set_light(kl["mode"], kl["color"], kl["multicolor"], kl["brightness"], kl["speed"])
            except Exception:  # noqa: BLE001
                pass
            if "dock" in snap:
                try:
                    with v9.Dock() as d:
                        d.set_light(True, snap["dock"]["mode"], snap["dock"]["brightness"], snap["dock"]["color"])
                except Exception:  # noqa: BLE001
                    pass
            self.sc8_dim[0] = 1.0
            st.pop("lights_dimmed", None)
            self.save_state(st)

    # ---------- loop ----------
    def _loop(self):
        if self.load_state().get("lights_dimmed"):  # app was closed while dark
            self.wake()
        while True:
            time.sleep(POLL_S)
            try:
                st = self.load_state()
                dimmed = bool(st.get("lights_dimmed"))
                idle = idle_seconds()
                if dimmed and (idle < POLL_S or not st.get("sleep_lights", True)):
                    self.wake()
                elif not dimmed and st.get("sleep_lights", True) and not st.get("music_light") and idle >= IDLE_S:
                    with self.lock:
                        asleep = mouse_asleep()
                    if asleep:
                        self.dim()
            except Exception:  # noqa: BLE001
                pass

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()
