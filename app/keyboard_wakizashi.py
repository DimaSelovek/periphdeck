"""Ardor Wakizashi (Sonix 0C45:8006). Protocol: docs/protocol-keyboard-wakizashi.md

The keyboard has no known command to read back its lighting settings (the vendor app keeps them
in its own database), so the app remembers what it last wrote in state.json.
"""
import time
from hidwin import HidDevice, HidError, list_paths

NAME = "Ardor Wakizashi"
IFACE = ("vid_0c45&pid_8006", "mi_00")
REPORT = 65  # report id 0 + 64 bytes

#  Factory default (layouts/87k-keyboard.xml: default_mode=11, brightness 15, speed 10); also what
#  the app restored on 2026-11-08 after testing all modes.
DEFAULT_LIGHT = {"mode": 0x0B, "color": "#ff0000", "multicolor": True, "brightness": 15, "speed": 10}
ORIGINAL_LIGHT = DEFAULT_LIGHT
BRIGHTNESS_MAX = SPEED_MAX = 15
CUSTOM_MODE = 0x80

# code -> (name, reacts to key presses, honours the colour). Names: vendor language/1033.lan ids 521..540,
# codes = position in that list (confirmed 2026-11-08 by writing each code and reading LED colours back).
MODES = {
    0x00: ("Выключена", False, False),
    0x01: ("Статичная", False, True),
    0x02: ("Подсветка нажатой клавиши", True, True),
    0x03: ("Гаснет нажатая клавиша", True, True),
    0x04: ("Мерцание", False, True),
    0x05: ("Падение", False, True),
    0x06: ("Разноцветная", False, False),
    0x07: ("Дыхание", False, True),
    0x08: ("Спектр", False, False),
    0x09: ("Наружу", False, True),
    0x0A: ("Прокрутка", False, True),
    0x0B: ("Волна (по умолчанию)", False, True),
    0x0C: ("Вращение", False, True),
    0x0D: ("Взрыв от нажатия", True, True),
    0x0E: ("Запуск от нажатия", True, True),
    0x0F: ("Круги от нажатия", True, True),
    0x10: ("Течение", False, True),
    0x11: ("Пульсация", False, True),
    0x12: ("Наклон", False, True),
    0x13: ("Челнок", False, True),
}


class NotConnected(Exception):
    pass


class Wakizashi:
    def __init__(self):
        paths = list_paths(*IFACE)
        if not paths:
            raise NotConnected("клавиатура не найдена")
        self.dev = HidDevice(paths[0], read_write=False)

    def close(self):
        self.dev.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _cmd(self, payload):
        buf = bytearray(REPORT)
        buf[1:1 + len(payload)] = payload
        self.dev.set_feature(buf)

    def _ack(self, cmd, tries=15):
        r = b""
        for _ in range(tries):
            time.sleep(0.03)
            r = self.dev.get_feature(0, REPORT)[1:]
            if r[0] == 0x04 and r[1] == cmd and r[3] == 0x01:
                return r
            if not (r[0] == 0x04 and r[1] == cmd and r[3] == 0xFF):  # 0xFF = still busy
                break
        raise HidError(f"клавиатура не подтвердила команду {cmd:02x}: {r[:9].hex(' ')}")

    def _begin(self, attempts=6, cmd=0x18):
        """04 18 session start (04 19 before a macro write); the keyboard answers 'ff' (busy) right after
        other traffic, so resend."""
        for i in range(attempts):
            self._cmd(bytes([0x04, cmd]))
            try:
                return self._ack(cmd, tries=4)
            except HidError:
                if i == attempts - 1:
                    raise
                time.sleep(0.1)

    def led_frame(self):
        """Current colour of every LED: {index: (r, g, b)}. Read-only (vendor app polls this constantly)."""
        for _attempt in range(4):  # the keyboard drops a request that arrives right after the previous frame
            self._cmd(bytes([0x04, 0xF5, 0, 0, 0, 0, 0, 0, 0x09]))
            leds, expect = {}, 0x00
            for _ in range(15):
                r = self.dev.get_feature(0, REPORT)[1:]
                if r[0] == expect and r[4] == expect + 1:  # data packet: [idx, r, g, b] × 16
                    for i in range(0, 64, 4):
                        leds[r[i]] = (r[i + 1], r[i + 2], r[i + 3])
                    if expect == 0x80:
                        return leds
                    expect += 0x10
                elif expect == 0x00:
                    time.sleep(0.01)
                else:
                    break
            time.sleep(0.02)
        return {}

    def status(self):
        """Session handshake 04 18 (sent by the vendor app before every write; changes nothing by itself).
        04 02 is not used: it answered 'ff' outside the vendor app's own sequence."""
        return self._begin()[:4].hex(" ")

    def _write_light_block(self, mode, rgb, multicolor, brightness, speed):
        r, g, b = rgb
        self._begin()
        self._cmd(bytes([0x04, 0x13, 0, 0, 0, 0, 0, 0, 0x01]))
        self._ack(0x13)
        self._cmd(bytes([mode, r, g, b, 0, 0, 0, 0, 1 if multicolor else 0, brightness, speed,
                         0, 0, 0, 0xAA, 0x55]))

    def set_light(self, mode, color, multicolor, brightness, speed):
        if mode not in MODES:
            raise ValueError("неизвестный режим")
        if not 1 <= brightness <= BRIGHTNESS_MAX:
            raise ValueError(f"яркость 1..{BRIGHTNESS_MAX}")
        if not 0 <= speed <= SPEED_MAX:
            raise ValueError(f"скорость 0..{SPEED_MAX}")
        if mode == 0x00:  # mode 0 alone leaves the keys lit; only brightness 0 darkens them (checked 2026-11-09)
            brightness = 0
        self._write_light_block(mode, parse_color(color), multicolor, brightness, speed)

    def set_custom(self, colors, brightness):
        """Per-key colours (mode 0x80). colors: {light_index: '#rrggbb'}; keys not listed stay dark."""
        if not 1 <= brightness <= BRIGHTNESS_MAX:
            raise ValueError(f"яркость 1..{BRIGHTNESS_MAX}")
        table = bytearray(9 * 64)
        for idx, color in colors.items():
            idx = int(idx)
            if not 1 <= idx < 9 * 16:
                raise ValueError(f"нет светодиода {idx}")
            table[idx * 4: idx * 4 + 4] = bytes([idx, *parse_color(color)])
        table[-2:] = b"\xAA\x55"
        self._write_light_block(CUSTOM_MODE, (0, 0, 0), False, brightness, 0)
        self._begin()
        self._cmd(bytes([0x04, 0x23, 0, 0, 0, 0, 0, 0, 0x09]))
        self._ack(0x23)
        for p in range(9):
            self._cmd(bytes(table[p * 64:(p + 1) * 64]))
            time.sleep(0.03)


    # --- keys & macros (captured from the vendor app 1.0.0.7, 2026-11-09) -------------------------
    def _send_table(self, cmd, packets, data):
        self._cmd(bytes([0x04, cmd, 0, 0, 0, 0, 0, 0, packets]))
        self._ack(cmd)
        for p in range(packets):
            self._cmd(bytes(data[p * 64:(p + 1) * 64]))
            time.sleep(0.035)  # cmd_delaytime 35 ms in the vendor layout file
        self._cmd(bytes([0x04, 0x02]))  # status/checksum query, as the vendor app does
        self._ack(0x02)

    def set_keymap(self, cells):
        """cells: {key_index: (type, a, b, c)}; keys not listed keep their own function.
        04 11 + 9 packets, cell n at n*4 (n = key_index), last two bytes AA 55, then 04 F0 (apply)."""
        table = bytearray(9 * 64)
        for idx, cell in cells.items():
            idx = int(idx)
            if not 1 <= idx < 143:
                raise ValueError(f"нет клавиши {idx}")
            table[idx * 4: idx * 4 + 4] = bytes(cell)
        table[-2:] = b"\xAA\x55"
        self._begin()
        self._send_table(0x11, 9, table)
        self._cmd(bytes([0x04, 0xF0]))
        self._ack(0xF0)

    def set_macros(self, macros):
        """macros: [[(hid_code, down, delay_ms), ...], ...]; macro i is referenced by key cell (06, i).
        04 19, 04 15 + 11 packets: u32 offsets of each macro from byte 0 (macros start at 400), each macro =
        u32 length in 4-byte words, 4 zero bytes, events [00 00 code B0|30 delay_lo delay_hi 00 50]."""
        blob = bytearray(11 * 64)
        pos = MACRO_DATA
        for i, events in enumerate(macros):
            body = bytearray()
            for code, down, delay in events:
                d = max(1, min(0xFFFF, int(delay)))
                body += bytes([0, 0, int(code) & 0xFF, 0xB0 if down else 0x30, d & 0xFF, d >> 8, 0, 0x50])
            rec = (len(body) // 4).to_bytes(4, "little") + bytes(4) + body  # length counts the events only
            if pos + len(rec) > len(blob) - 2 or i * 4 + 4 > MACRO_DATA:
                raise ValueError(f"макросы не помещаются в память клавиатуры (максимум ~{MACRO_EVENTS} нажатий/отпусканий на все)")
            blob[i * 4: i * 4 + 4] = pos.to_bytes(4, "little")
            blob[pos:pos + len(rec)] = rec
            pos += len(rec)
        blob[-2:] = b"\xAA\x55"
        self._begin(cmd=0x19)
        self._send_table(0x15, 11, blob)


MACRO_DATA = 400                       # first macro byte; bytes 0..399 hold the offsets
MACRO_EVENTS = (11 * 64 - 2 - MACRO_DATA) // 8 - 1
MODIFIERS = {"ctrl": 0x01, "shift": 0x02, "alt": 0x04, "win": 0x08}
CELL_KEY, CELL_MEDIA, CELL_MACRO = 0x02, 0x03, 0x06
MEDIA = {0x00CD: "Пауза / старт", 0x00B5: "Следующий трек", 0x00B6: "Предыдущий трек", 0x00B7: "Стоп",
         0x00E2: "Без звука", 0x00E9: "Громче", 0x00EA: "Тише", 0x0183: "Медиаплеер", 0x018A: "Почта",
         0x0192: "Калькулятор", 0x0194: "Мой компьютер", 0x0223: "Браузер: домой", 0x0221: "Поиск",
         0x006F: "Ярче экран", 0x0070: "Темнее экран"}


def cell_of(action):
    """UI action -> 4-byte cell.  {'type':'default'} | {'type':'key','code':0x1d,'mods':['ctrl']} |
    {'type':'media','usage':0xE9} | {'type':'macro','index':0} | {'type':'off'}"""
    t = action.get("type")
    if t == "key":
        mods = sum(MODIFIERS[m] for m in action.get("mods", []))
        return (CELL_KEY, mods, int(action["code"]) & 0xFF, 0)
    if t == "off":
        return (CELL_KEY, 0, 0, 0)
    if t == "media":
        u = int(action["usage"])
        if u not in MEDIA:
            raise ValueError("неизвестная мультимедийная функция")
        return (CELL_MEDIA, u & 0xFF, u >> 8, 0)
    if t == "macro":
        return (CELL_MACRO, int(action["index"]) & 0xFF, 0, 0)
    raise ValueError("неизвестное действие клавиши")


def parse_color(s):
    if not (isinstance(s, str) and len(s) == 7 and s[0] == "#"):
        raise ValueError("цвет в формате #rrggbb")
    return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
