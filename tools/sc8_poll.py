r"""Poll the fifine SC8 status (A5 5A FE 00 16 + GetInputReport, as fifine Genie does) and the 9-byte feature
report, and log every byte that changes. Used to find which bytes follow the knobs.
    .venv\Scripts\python tools\sc8_poll.py 150 captures\sc8_poll.log
LED colour bytes (18..53) are ignored: they change all the time in music mode.
"""
import ctypes
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import fifine_sc8 as sc8  # noqa: E402
from hidwin import HidDevice, list_paths  # noqa: E402

SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
OUT = open(sys.argv[2], "w", encoding="utf-8") if len(sys.argv) > 2 else sys.stdout
hid = ctypes.WinDLL("hid")
hid.HidD_GetInputReport.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
dev = HidDevice(list_paths(*sc8.IFACE)[0], read_write=True)


def status():
    b = bytearray(257)
    b[1:6] = bytes([0xA5, 0x5A, 0xFE, 0x00, 0x16])
    dev.write(bytes(b))
    time.sleep(0.03)
    buf = ctypes.create_string_buffer(257)
    return buf.raw[1:] if hid.HidD_GetInputReport(dev.h, buf, 257) else None


def feature():
    try:
        return bytes(dev.get_feature(0, 9))
    except Exception:  # noqa: BLE001
        return None


t0 = time.monotonic()
# Successive replies alternate between two pages (music EQ / mic EQ tables from byte 54 on), so each reply is
# compared with the previous reply of the same page.
last, last_f = {}, feature()
print("feature", last_f.hex(" ") if last_f else None, file=OUT, flush=True)
while time.monotonic() - t0 < SECONDS:
    time.sleep(0.05)
    s, f = status(), feature()
    t = time.monotonic() - t0
    if s:
        page = s[54]
        prev = last.get(page)
        if prev is None:
            print(f"page {page} " + s[:160].hex(" "), file=OUT, flush=True)
        else:
            ch = [(i, prev[i], s[i]) for i in range(len(s)) if s[i] != prev[i] and not 18 <= i <= 53]
            if ch:
                print(f"{t:7.2f} p{page} " + " ".join(f"[{i}] {a:02x}->{b:02x}" for i, a, b in ch[:16]), file=OUT, flush=True)
        last[page] = s
    if f and last_f and f != last_f:
        print(f"{t:7.2f} feature {last_f.hex(' ')} -> {f.hex(' ')}", file=OUT, flush=True)
    last_f = f or last_f
print("done", file=OUT, flush=True)
