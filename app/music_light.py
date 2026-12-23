"""Music-reactive lighting: whatever plays in Windows drives the keyboard and the SC8.

Audio: WASAPI loopback of every output device (PyAudioWPatch), the loudest one wins, so it works whether the
music goes to the SC8, the MCHOSE headset or the monitor. A 16-band log spectrum (numpy FFT) with auto gain.

Only devices with a live, RAM-only colour command take part (no flash wear):
- keyboard: light mode 0x80 + 04 20 frames ([key_index, R, G, B] list, 8 packets) — what the Ardor app's music
  visualizer streams (KeyboardDlg::UpdateMusicEffect -> SendMusicLightData); ~7 frames/s.
- SC8: 0x0B colour frames (fifine Genie streams them at 15 fps).
Mouse and dock only have settings writes (flash), so they keep their own lighting.

Desk layout (left -> right): keyboard, dock, SC8, mouse. The spectrum runs across the keyboard bass -> treble
from left to right and continues on the SC8 (the top bands), so a beat rolls from left to right.
"""
import colorsys
import json
import os
import threading
import time

import numpy as np

import fifine_sc8 as sc8
import keyboard_wakizashi as kb

BANDS = 16
RATE_BLOCK = 1024
LAYOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "layout-87k.json")


class Analyzer:
    """Reads all loopback devices, keeps self.levels (BANDS floats 0..1) and self.bass."""

    def __init__(self):
        self.levels = np.zeros(BANDS)
        self.bass = 0.0
        self._peak = np.full(BANDS, 0.05)  # per-band auto gain: treble is far quieter than bass
        self._stop = threading.Event()
        self._latest = {}  # device index -> (rms, spectrum, time)
        self._threads = []

    def start(self):
        import pyaudiowpatch as pa
        self._pa = pa.PyAudio()
        for d in self._pa.get_loopback_device_info_generator():
            t = threading.Thread(target=self._read, args=(d,), daemon=True)
            t.start()
            self._threads.append(t)
        threading.Thread(target=self._mix, daemon=True).start()

    def stop(self):
        self._stop.set()

    def _read(self, d):
        import pyaudiowpatch as pa
        rate, ch = int(d["defaultSampleRate"]), max(1, d["maxInputChannels"])
        try:
            s = self._pa.open(format=pa.paFloat32, channels=ch, rate=rate, input=True,
                              input_device_index=d["index"], frames_per_buffer=RATE_BLOCK)
        except Exception:  # noqa: BLE001 — device busy / exclusive
            return
        edges = np.geomspace(40, min(16000, rate / 2 - 1), BANDS + 1)
        freqs = np.fft.rfftfreq(RATE_BLOCK, 1 / rate)
        idx = [np.where((freqs >= edges[i]) & (freqs < edges[i + 1]))[0] for i in range(BANDS)]
        win = np.hanning(RATE_BLOCK)
        try:
            while not self._stop.is_set():
                b = np.frombuffer(s.read(RATE_BLOCK, exception_on_overflow=False), dtype=np.float32)
                mono = b.reshape(-1, ch).mean(axis=1)
                mag = np.abs(np.fft.rfft(mono * win))
                spec = np.array([mag[i].mean() if len(i) else 0.0 for i in idx])
                self._latest[d["index"]] = (float(np.sqrt((mono * mono).mean())), spec, time.monotonic())
        finally:
            s.close()

    def _mix(self):
        while not self._stop.is_set():
            time.sleep(0.02)
            now = time.monotonic()
            live = [v for v in self._latest.values() if now - v[2] < 0.3]
            if not live:
                target = np.zeros(BANDS)
            else:
                rms, spec, _ = max(live, key=lambda v: v[0])
                spec = np.log1p(spec * 4)
                floor = max(0.05, float(spec.max()) * 0.12)  # keep near-silent bands from flickering
                self._peak = np.maximum(np.maximum(self._peak * 0.997, spec), floor)
                target = np.clip(spec / self._peak, 0, 1) ** 1.5 if rms > 1e-4 else np.zeros(BANDS)
            # fast attack, slow decay
            self.levels = np.where(target > self.levels, target, self.levels * 0.85)
            self.bass = float(self.levels[:3].mean())


def _hsv(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, max(0.0, min(1.0, v)))
    return int(r * 255), int(g * 255), int(b * 255)


class MusicLight:
    def __init__(self, lock, load_state, sc8_override):
        """sc8_override: one-item list; while [0] is True the server's SC8 colour keeper stays quiet."""
        self.lock, self.load_state, self.sc8_override = lock, load_state, sc8_override
        self.running = False
        keys = json.load(open(LAYOUT, encoding="utf-8"))
        xs = [k["x"] + k["w"] / 2 for k in keys]
        ys = sorted({k["y"] for k in keys})
        x0, x1 = min(xs), max(xs)
        # band 0..12 across the keyboard (the top bands go to the SC8), row 0 = bottom
        self.keys = [(k["k"], min(12, int((k["x"] + k["w"] / 2 - x0) / (x1 - x0 + 1) * 13)),
                      len(ys) - 1 - ys.index(k["y"]), len(ys)) for k in keys]

    def start(self):
        if self.running:
            return
        self.running = True
        self.an = Analyzer()
        self.an.start()
        self.sc8_override[0] = True
        threading.Thread(target=self._keyboard, daemon=True).start()
        threading.Thread(target=self._soundcard, daemon=True).start()

    def stop(self):
        if not self.running:
            return
        self.running = False
        self.an.stop()
        time.sleep(0.4)
        self.sc8_override[0] = False
        self._restore_keyboard()

    def _hue(self, band):
        base = (time.monotonic() / 40) % 1.0          # palette drifts slowly
        return 0.78 - band / 16 * 0.30 + base * 0.15  # violet (bass) -> pink/blue (treble)

    def _keyboard(self):
        k = None
        while self.running:
            try:
                if k is None:
                    with self.lock:
                        k = kb.Wakizashi()
                        k._write_light_block(kb.CUSTOM_MODE, (0, 0, 0), False, kb.BRIGHTNESS_MAX, 0)
                lv, bass = self.an.levels.copy(), self.an.bass
                table = bytearray(8 * 64)
                for n, (idx, band, row, rows) in enumerate(self.keys):
                    level = lv[band]
                    on = level * rows - row  # bar height: bottom rows light first
                    v = 0.08 + 0.92 * max(0.0, min(1.0, on)) if on > 0 else 0.06 + 0.25 * bass
                    table[n * 4:n * 4 + 4] = bytes([idx, *_hsv(self._hue(band), 0.85 - 0.3 * bass, v)])
                with self.lock:
                    k._begin()
                    k._cmd(bytes([0x04, 0x20, 0, 0, 0, 0, 0, 0, 0x08]))
                    k._ack(0x20)
                    for p in range(8):
                        k._cmd(bytes(table[p * 64:(p + 1) * 64]))
                    k._cmd(bytes([0x04, 0x02]))
                    k._ack(0x02)
            except Exception:  # noqa: BLE001 — keyboard unplugged / busy: retry later
                if k:
                    try:
                        k.close()
                    except Exception:  # noqa: BLE001
                        pass
                k = None
                time.sleep(2)
        if k:
            k.close()

    # SC8 LED order -> column on the card (SC8.js vLedPositions [row, col]); columns 1..6 left -> right
    SC8_COLS = [3, 2, 1, 4, 5, 6, 5, 4, 4, 4, 5, 6]

    def _soundcard(self):
        d = None
        while self.running:
            try:
                if self.sc8_override[0] is False:  # user picked an SC8 colour/effect: hands off
                    time.sleep(0.5)
                    continue
                if d is None:
                    if not sc8.connected():
                        time.sleep(2)
                        continue
                    d = sc8.SC8()
                lv, bass = self.an.levels, self.an.bass
                leds = []
                for col in self.SC8_COLS:
                    band = min(BANDS - 1, int((col - 1) / 6 * BANDS))  # whole spectrum across the card
                    v = 0.04 + 0.96 * max(float(lv[band]), bass * 0.35)
                    leds.append(_hsv(self._hue(band), 0.85 - 0.3 * bass, v))
                d.set_led_colors(leds)
                time.sleep(1 / 15)
            except Exception:  # noqa: BLE001
                if d:
                    try:
                        d.close()
                    except Exception:  # noqa: BLE001
                        pass
                d = None
                time.sleep(2)
        if d:
            d.close()

    def _restore_keyboard(self):
        st = self.load_state()
        kl = st.get("keyboard_light", kb.DEFAULT_LIGHT)
        try:
            with self.lock, kb.Wakizashi() as k:
                if kl["mode"] == kb.CUSTOM_MODE:
                    k.set_custom(st.get("keyboard_custom", {}), kl["brightness"])
                else:
                    k.set_light(kl["mode"], kl["color"], kl["multicolor"], max(1, kl["brightness"]), kl["speed"])
        except Exception:  # noqa: BLE001
            pass
