r"""Experiment: can the SC8 knobs be read through its audio loopback?
The knobs are invisible over HID, but with "internal recording" on, what is played to the card comes back in its
microphone stream. This plays a 1000 Hz tone to "SC8 Chat" and a 1500 Hz tone to "SC8 Game", records
"SC8 Mic" and logs the level of each tone, plus anything the card sends on its consumer-control interface.
    .venv\Scripts\python tools\sc8_pilot.py 150 captures\sc8_pilot.log
Internal recording is switched back to what it was at the end.
"""
import ctypes
import os
import sys
import threading
import time

import numpy as np
import pyaudiowpatch as pa

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import fifine_sc8 as sc8  # noqa: E402
from hidwin import HidDevice, list_paths  # noqa: E402

SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
OUT = open(sys.argv[2], "w", encoding="utf-8") if len(sys.argv) > 2 else sys.stdout
T0 = time.monotonic()
LOCK = threading.Lock()
TONES = {"chat": 1000.0, "game": 1500.0}
AMP = 0.1


def log(msg):
    with LOCK:
        print(f"{time.monotonic() - T0:7.2f} {msg}", file=OUT, flush=True)


def running():
    return time.monotonic() - T0 < SECONDS


def card_status(dev):
    hid = ctypes.WinDLL("hid")
    hid.HidD_GetInputReport.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    b = bytearray(257)
    b[1:6] = bytes([0xA5, 0x5A, 0xFE, 0x00, 0x16])
    dev.write(bytes(b))
    time.sleep(0.05)
    buf = ctypes.create_string_buffer(257)
    return buf.raw[1:] if hid.HidD_GetInputReport(dev.h, buf, 257) else None


def find(p, name, want_input):
    wasapi = p.get_host_api_info_by_type(pa.paWASAPI)["index"]
    for i in range(p.get_device_count()):
        d = p.get_device_info_by_index(i)
        if d["hostApi"] != wasapi or name not in d["name"] or d.get("isLoopbackDevice"):
            continue
        if (d["maxInputChannels"] > 0) == want_input:
            return d
    return None


def play(p, d, freq):
    rate, ch = int(d["defaultSampleRate"]), d["maxOutputChannels"]
    s = p.open(format=pa.paFloat32, channels=ch, rate=rate, output=True, output_device_index=d["index"])
    n, phase = 2048, 0.0
    while running():
        t = (np.arange(n) + phase) / rate
        block = (AMP * np.sin(2 * np.pi * freq * t)).astype(np.float32)
        s.write(np.repeat(block, ch).tobytes())
        phase += n
    s.close()


def record(p, d):
    rate, ch = int(d["defaultSampleRate"]), d["maxInputChannels"]
    s = p.open(format=pa.paFloat32, channels=ch, rate=rate, input=True, input_device_index=d["index"], frames_per_buffer=4800)
    n = 9600  # 0.2 s at 48 kHz -> 5 Hz bins
    win = np.hanning(n)
    last = {}
    buf = np.zeros(0, dtype=np.float32)
    while running():
        b = np.frombuffer(s.read(4800, exception_on_overflow=False), dtype=np.float32).reshape(-1, ch).mean(axis=1)
        buf = np.concatenate([buf, b])[-n:]
        if len(buf) < n:
            continue
        mag = np.abs(np.fft.rfft(buf * win)) / (n / 4)
        freqs = np.fft.rfftfreq(n, 1 / rate)
        cur = {}
        for name, f in TONES.items():
            k = int(np.argmin(np.abs(freqs - f)))
            cur[name] = round(20 * np.log10(max(float(mag[k - 2:k + 3].max()), 1e-7)), 1)
        if not last or any(abs(cur[k] - last[k]) >= 1.5 for k in cur):
            last = cur
            log(f"tones dB chat={cur['chat']:6.1f} game={cur['game']:6.1f}")
    s.close()


def consumer():
    for path in list_paths("vid_3142&pid_0c88", "mi_04"):
        try:
            dev = HidDevice(path, read_write=False)
        except Exception as e:  # noqa: BLE001
            log(f"consumer: can't open: {e}")
            continue
        while running():
            r = dev.read(3, 500)
            if r is not None:
                log("consumer " + bytes(r[:3]).hex(" "))
        dev.close()


card = HidDevice(list_paths(*sc8.IFACE)[0], read_write=True)
st = card_status(card)
in_record = st[15] if st else 0
log(f"internal recording was {in_record}; switching it on")
card.write(sc8.packet(sc8.COMMANDS["inRecord"][0], 1))
p = pa.PyAudio()
chat, game, mic = find(p, "fifine SC8 Chat", False), find(p, "fifine SC8 Game", False), find(p, "fifine SC8 Mic", True)
log(f"devices: chat={bool(chat)} game={bool(game)} mic={bool(mic)}")
threads = [threading.Thread(target=consumer, daemon=True)]
if mic:
    threads.append(threading.Thread(target=record, args=(p, mic), daemon=True))
if chat:
    threads.append(threading.Thread(target=play, args=(p, chat, TONES["chat"]), daemon=True))
if game:
    threads.append(threading.Thread(target=play, args=(p, game, TONES["game"]), daemon=True))
for t in threads:
    t.start()
for t in threads:
    t.join()
card.write(sc8.packet(sc8.COMMANDS["inRecord"][0], in_record))
log(f"internal recording restored to {in_record}")
log("done")
