r"""Log what the fifine SC8 sends on its HID interfaces (knobs, buttons) for N seconds.
    .venv\Scripts\python tools\sc8_listen.py 300 captures\sc8_knobs.log
Each distinct report is printed once per change, with a timestamp and the interface it came from.
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from hidwin import HidDevice, list_paths  # noqa: E402

SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
OUT = open(sys.argv[2], "w", encoding="utf-8") if len(sys.argv) > 2 else sys.stdout
T0 = time.monotonic()
LOCK = threading.Lock()


def listen(name, path, size):
    try:
        dev = HidDevice(path, read_write=False)
    except Exception as e:  # noqa: BLE001
        with LOCK:
            print(f"{name}: can't open: {e}", file=OUT, flush=True)
        return
    last = None
    while time.monotonic() - T0 < SECONDS:
        r = dev.read(size, 500)
        if r is None:
            continue
        data = bytes(r[:24])
        if data != last:
            last = data
            with LOCK:
                print(f"{time.monotonic() - T0:7.2f} {name} {data.hex(' ')}", file=OUT, flush=True)
    dev.close()


threads = []
for name, match, size in (("consumer", "mi_04", 3), ("vendor", "mi_05", 257)):
    for p in list_paths("vid_3142&pid_0c88", match):
        t = threading.Thread(target=listen, args=(name, p, size), daemon=True)
        t.start()
        threads.append(t)
print(f"listening on {len(threads)} interfaces for {SECONDS} s", file=OUT, flush=True)
for t in threads:
    t.join()
print("done", file=OUT, flush=True)
