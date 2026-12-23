"""fifine SC8 (AmpliGame SC8, 3142:0C88). Protocol taken from the vendor app fifine Genie 1.6.84:
resources/app/dist/plugins/Feifan/SC8.js (configData) and the option lists in dist/assets/index-*.js.

Every setting is one output report (id 0, 256 data bytes):  A5 5A FE 02 <cmd> <value> 16 00 ...
The SC8 does not report its state back (only the SC9 does), so the app remembers what it last wrote.
"""
from hidwin import HidDevice, list_paths

NAME = "fifine SC8"
IFACE = ("vid_3142&pid_0c88", "mi_05")   # usage page 0xFF00, usage 0x55AA
REPORT = 257

# key -> (command byte, label, kind)
COMMANDS = {
    "light":      (0x00, "Режим подсветки", "light"),
    "lightOn":    (0x11, "Подсветка", "switch"),
    "micMute":    (0x01, "Микрофон выключен", "switch"),
    "noise":      (0x02, "Шумоподавление", "switch"),
    "virtual71":  (0x03, "Виртуальный 7.1", "switch"),
    "voice":      (0x04, "Смена голоса", "voice"),
    "monitor":    (0x05, "Мониторинг микрофона", "switch"),
    "phantom48v": (0x06, "Фантомное питание 48V", "switch"),
    "auxMute":    (0x07, "AUX выключен", "switch"),
    "phonesMute": (0x08, "Наушники выключены", "switch"),
    "eq":         (0x09, "Пресет эквалайзера", "eq"),
    "inRecord":   (0x10, "Внутренняя запись", "switch"),
}
VOICES = {0: "Без эффекта", 1: "Электронный", 2: "Старик", 3: "Монстр", 4: "Робот",
          5: "Мегафон", 6: "Ребёнок", 7: "Женский", 8: "Мужской"}
EQ_PRESETS = {0: "По умолчанию", 1: "Кино", 2: "Музыка", 3: "Игры"}   # table "Gve" in fifine Genie
EQ_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]  # custom EQ bands (cmd 0x0A)
EQ_MIN, EQ_MAX = -12, 12
LIGHT_MODES = {i: f"Режим {i}" for i in range(1, 16)}                  # 3208: modes 1..15


class NotConnected(Exception):
    pass


def packet(cmd, value):
    buf = bytearray(REPORT)
    buf[1:8] = bytes([0xA5, 0x5A, 0xFE, 0x02, cmd, value & 0xFF, 0x16])
    return bytes(buf)


def validate(key, value):
    if key not in COMMANDS:
        raise ValueError("неизвестная настройка")
    kind = COMMANDS[key][2]
    allowed = {"switch": (0, 1), "voice": VOICES, "eq": EQ_PRESETS, "light": LIGHT_MODES}[kind]
    if value not in allowed:
        raise ValueError(f"недопустимое значение {value}")


class SC8:
    def __init__(self):
        paths = list_paths(*IFACE)
        if not paths:
            raise NotConnected("SC8 не найдена")
        self.dev = HidDevice(paths[0], read_write=True)

    def close(self):
        self.dev.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def set(self, key, value):
        validate(key, value)
        self.dev.write(packet(COMMANDS[key][0], value))
        if key == "voice":  # the vendor app turns real-time monitoring on after picking a voice
            self.dev.write(packet(COMMANDS["monitor"][0], 1))

    def set_custom_eq(self, gains, channel="music"):
        """10-band parametric EQ, SC8.js sendAM9Eq: A5 5A FE 66 0A <0 music | 1 mic> + 10 x
        [01 00, type, f0, q*1024, gain*256] (little-endian u16, gain signed) + 16.
        All bands are peaking filters (type 0, as in the vendor presets) at EQ_FREQS, Q 0.707."""
        gains = [int(g) for g in gains]
        if len(gains) != len(EQ_FREQS) or any(not EQ_MIN <= g <= EQ_MAX for g in gains):
            raise ValueError(f"нужно {len(EQ_FREQS)} полос от {EQ_MIN} до {EQ_MAX} дБ")
        if channel not in ("music", "mic"):
            raise ValueError("канал: music или mic")
        body = [0xA5, 0x5A, 0xFE, 0x66, 0x0A, 0 if channel == "music" else 1]
        for f, g in zip(EQ_FREQS, gains):
            for v in (1, 0, f, round(0.707 * 1024), (g * 256) & 0xFFFF):  # enable, type, f0, q, gain
                body += [v & 0xFF, v >> 8]
        body.append(0x16)
        self.dev.write(bytes([0]) + bytes(body) + bytes(REPORT - 1 - len(body)))

    def set_led_colors(self, leds):
        """12 LEDs, each its own colour (same 0x0B frame as fifine Genie's Render())."""
        body = [0xA5, 0x5A, 0xFE, 2 + 12 * 3, 0x0B, 12] + [c for rgb in leds[:12] for c in rgb] + [0x16]
        self.dev.write(bytes([0]) + bytes(body) + bytes(REPORT - 1 - len(body)))

    def set_led_color(self, rgb):
        """All 12 LEDs one colour, SC8.js Render(): A5 5A FE 26 0B 0C + 12 x RGB + 16."""
        body = [0xA5, 0x5A, 0xFE, 2 + 12 * 3, 0x0B, 12] + list(rgb) * 12 + [0x16]
        self.dev.write(bytes([0]) + bytes(body) + bytes(REPORT - 1 - len(body)))


def connected():
    return bool(list_paths(*IFACE))
