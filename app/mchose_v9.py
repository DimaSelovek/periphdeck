"""MCHOSE V9 Turbo+ headset and its magnetic charging dock.

Found 2026-11-08 by capturing MCHOSE HUB (USBPcap) and testing on the device:
- Dock / dongle 3837:6008, HID usage page 0xFF00, report id 0, 64 bytes in/out.
  AA 07                      -> read settings; reply AA 07 02 00 00 1E <block> ... "V9 Turbo"
  AA 27 00 00 00 0A <block>  -> apply dock light; reply AA 27 02 00 00 01
  block (10 bytes): [on, mode, 05, 00, brightness 0..4, 00, R, G, B, 00]
  mode: 00 static, 04 rainbow, 01 another effect picked in MCHOSE HUB (02/03 untested).
  The dock keeps the setting and returns it in AA 07 (byte 2 reads back as 06, byte 9 echoes B).
- EQ, virtual 7.1, sound modes and mic monitoring are NOT sent over USB: MCHOSE HUB does them
  in the C-Media audio driver / its own software (MicListen.dll), so they are not controllable here.
"""
from hidwin import HidDevice, HidError, list_paths

NAME = "MCHOSE V9 Turbo+"
DOCK = ("vid_3837&pid_6008",)
HEADSET = ("vid_3837&pid_600a",)
LIGHT_MODES = {0: "Статичный", 1: "Эффект из M HUB", 4: "Радуга"}
BRIGHTNESS_MAX = 4


class NotConnected(Exception):
    pass


class Dock:
    def __init__(self):
        paths = list_paths(*DOCK)
        if not paths:
            raise NotConnected("док наушников не найден")
        self.dev = HidDevice(paths[0], read_write=True)

    def close(self):
        self.dev.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _cmd(self, payload, expect):
        while self.dev.read(65, 5) is not None:  # drop stale reports
            pass
        self.dev.write(bytes([0]) + bytes(payload) + bytes(64 - len(payload)))
        for _ in range(6):
            r = self.dev.read(65, 500)
            if r is None:
                break
            if r[1] == 0xAA and r[2] == expect:
                return r[1:]
        raise HidError(f"док не ответил на AA {expect:02X}")

    def read(self):
        r = self._cmd([0xAA, 0x07], 0x07)
        b = r[6:16]
        name = bytes(r[21:30]).split(b"\0")[0].decode("ascii", "replace")
        return {"on": bool(b[0]), "mode": b[1], "brightness": b[4],
                "color": "#%02x%02x%02x" % (b[6], b[7], b[8]), "model": name}

    def set_light(self, on, mode, brightness, color):
        if mode not in LIGHT_MODES:
            raise ValueError("неизвестный режим")
        if not 0 <= brightness <= BRIGHTNESS_MAX:
            raise ValueError(f"яркость 0..{BRIGHTNESS_MAX}")
        r, g, b = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
        block = [1 if on else 0, mode, 0x05, 0x00, brightness, 0x00, r, g, b, 0x00]
        rep = self._cmd([0xAA, 0x27, 0, 0, 0, 0x0A] + block, 0x27)
        if rep[5] != 0x01:
            raise HidError("док отклонил настройку")


def headset_connected():
    return bool(list_paths(*HEADSET))


def _headset_cmd(payload, expect=None):
    """Send 55 xx ... to the headset (col05, report id 0x55); returns the matching reply or None."""
    paths = list_paths(*HEADSET, "col05")
    if not paths:
        raise NotConnected("наушники не найдены")
    dev = HidDevice(paths[0], read_write=True)
    try:
        while dev.read(64, 5) is not None:
            pass
        dev.write(bytes(payload) + bytes(64 - len(payload)))
        for _ in range(5):
            r = dev.read(64, 400)
            if r is None:
                return None
            if r[0] == 0x55 and r[1] == (expect if expect is not None else payload[1]):
                return r
        return None
    finally:
        dev.close()


def set_sound_mode(mode):
    """55 22 <mode>: MCHOSE HUB sent 02 and 04 while the user switched sound modes (meaning unconfirmed)."""
    if mode not in (2, 4):
        raise ValueError("режим 2 или 4")
    _headset_cmd([0x55, 0x22, mode])


GAME_MODES = {1: "Game mode 1", 2: "Game mode 2"}


def set_game_mode(mode):
    """55 21 01 <0|1>: switches Game mode 1 / 2 (user-confirmed 2026-11-09 that this command toggles the two
    game modes; which byte is which mode is assumed: 00 = mode 1)."""
    if mode not in GAME_MODES:
        raise ValueError("game mode 1 или 2")
    _headset_cmd([0x55, 0x21, 0x01, mode - 1])


def headset_battery():
    """Headset battery via its own HID interface (600A col05, report id 0x55).
    55 65 01 -> 55 65 <percent> <state>; 55 65 64 02 = 100 % (state 02 meaning unknown).
    Returns None when the headset reports 0 (off / not linked)."""
    paths = list_paths(*HEADSET, "col05")
    if not paths:
        return None
    dev = HidDevice(paths[0], read_write=True)
    try:
        while dev.read(64, 5) is not None:
            pass
        dev.write(bytes([0x55, 0x65, 0x01]) + bytes(61))  # without the 01 the reply is 55 65 00 00
        for _ in range(5):
            r = dev.read(64, 400)
            if r is None:
                break
            if r[0] == 0x55 and r[1] == 0x65:
                return {"percent": r[2], "state": r[3]} if 0 < r[2] <= 100 else None
        return None
    finally:
        dev.close()
