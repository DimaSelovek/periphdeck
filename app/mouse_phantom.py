"""Ardor Phantom Pro V2 (Compx CX52850 + dongle CX52650N). Protocol: docs/protocol-mouse-phantom-pro-v2.md"""
import contextlib
import time
from hidwin import HidDevice, HidError, list_paths

NAME = "Ardor Phantom Pro V2"
DONGLE = ("vid_3554&pid_f52d", "mi_01&col05")
WIRED = ("vid_3554&pid_f52e", "mi_01&col05")  # mouse on a cable: same protocol, talks directly

CMD_DRIVER_MODE = 0x02
CMD_DONGLE_STATUS = 0x03
CMD_MOUSE_STATUS = 0x04
CMD_WRITE = 0x07
CMD_READ = 0x08

POLLING = {1: 1000, 2: 500, 4: 250, 8: 125}          # 1 and 2 confirmed by capture
POLLING_CONFIRMED = {1, 2}
# Button functions, from the vendor driver (Language/0-English.xml, "type"/"value").
# Slot k at 0x60+4k: [type, value lo, value hi?, chk]. Media keys are type 05 with value 0 in the slot and the
# key itself in a data block at 0x100+0x20k: [02, 82, lo, hi, 42, lo, hi, chk] (press + release of consumer
# usage lo|hi<<8), found in the mouse after Play/Pause had been assigned with the vendor app.
BUTTON_NAMES = {(1, 0x01): "Левая кнопка", (1, 0x02): "Правая кнопка", (1, 0x04): "Колесо (нажатие)",
                (1, 0x08): "Назад", (1, 0x10): "Вперёд",
                (2, 0x01): "DPI по кругу", (2, 0x02): "DPI +", (2, 0x03): "DPI −",
                (7, 0x00): "Смена частоты опроса",
                (0, 0x00): "Отключена"}
MEDIA_KEYS = {0x00CD: "Пауза / старт музыки", 0x00B5: "Следующий трек", 0x00B6: "Предыдущий трек",
              0x00B7: "Стоп", 0x00E2: "Без звука", 0x00E9: "Громче", 0x00EA: "Тише", 0x0183: "Медиаплеер"}
MEDIA_TYPE = 5
KEYDATA = 0x100
EDITABLE_SLOTS = range(1, 6)  # the left button stays a left click, so the mouse can't lock itself out


def button_actions():
    """code -> name for every assignable action; codes 't:v' or 'm:XXXX' (media usage, hex)."""
    acts = {f"{t}:{v}": n for (t, v), n in BUTTON_NAMES.items()}
    acts.update({f"m:{u:04X}": n for u, n in MEDIA_KEYS.items()})
    return acts
LIGHT_MODES = {0: "Выключена", 1: "Радуга (движение)", 2: "Один цвет", 3: "Радуга (статично)",
               4: "Неон", 5: "Радуга (мерцание)", 6: "Разноцветная статично"}  # from vendor Language/0-English.xml
BUTTON_SLOTS =["Левая", "Правая", "Колесо", "Боковая задняя", "Боковая передняя", "Под колесом"]

CONFIG_SIZE = 0xC0
MAX_STAGES = 8


def packet(cmd, addr=0, data=b"", length=None):
    b = bytearray(17)
    b[0], b[1], b[3], b[4] = 0x08, cmd, addr >> 8, addr & 0xFF
    b[5] = len(data) if length is None else length
    b[6:6 + len(data)] = data
    b[16] = (0x55 - sum(b[:16])) & 0xFF
    return bytes(b)


def pair(v):
    """Value stored with its complement: [v, 0x55 - v]."""
    return bytes([v, (0x55 - v) & 0xFF])


def quad(a, b, c):
    return bytes([a, b, c, (0x55 - (a + b + c)) & 0xFF])


def dpi_to_code(dpi):
    if not 50 <= dpi <= 26000 or dpi % 50:
        raise ValueError("DPI must be 50..26000 in steps of 50")
    v = dpi // 50 - 1
    return v & 0xFF, (v >> 8) & 0xFF


class NotConnected(Exception):
    pass


class MouseAsleep(Exception):
    pass


class PhantomProV2:
    def __init__(self):
        # On a cable the dongle reports the mouse as offline, so prefer the direct connection.
        wired = list_paths(*WIRED)
        paths = wired or list_paths(*DONGLE)
        if not paths:
            raise NotConnected("мышь и её донгл не найдены")
        self.wired = bool(wired)
        self.dev = HidDevice(paths[0], read_write=True)

    def close(self):
        self.dev.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # --- transport -------------------------------------------------------
    def _xfer(self, pkt, timeout_ms=400):
        # drop stale input reports (late answers to earlier requests)
        while self.dev.read(17, timeout_ms=1) is not None:
            pass
        self.dev.write(pkt)
        deadline = time.monotonic() + timeout_ms / 1000
        while True:
            left = int((deadline - time.monotonic()) * 1000)
            if left <= 0:
                return None
            r = self.dev.read(17, timeout_ms=left)
            if r is None:
                return None
            # a reply must echo command AND address (bytes 1, 3, 4) and carry a valid checksum,
            # otherwise it is a late answer to a previous request
            if (len(r) == 17 and r[0] == 0x08 and r[1] == pkt[1] and r[3] == pkt[3] and r[4] == pkt[4]
                    and (pkt[1] not in (CMD_READ, CMD_WRITE) or r[5] == pkt[5])
                    and (sum(r[:16]) + r[16]) & 0xFF == 0x55):
                return r

    def mouse_online(self):
        r = self._xfer(packet(CMD_DONGLE_STATUS))
        if r is None:
            raise HidError("донгл не отвечает")
        return r[6] == 1

    def wait_online(self, seconds=0.0):
        end = time.monotonic() + seconds
        while True:
            if self.mouse_online():
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.3)

    def read_mem(self, addr, length):
        out = bytearray()
        while len(out) < length:
            n = min(10, length - len(out))
            a = addr + len(out)
            for _ in range(3):  # the mouse occasionally drops one answer over the radio
                r = self._xfer(packet(CMD_READ, a, length=n))
                if r is not None:
                    break
            else:
                raise MouseAsleep("мышь не ответила на чтение")
            out += r[6:6 + n]
        return bytes(out)

    @contextlib.contextmanager
    def driver_mode(self):
        """Settings written outside 'driver mode' land in flash but the sensor keeps the old DPI.
        The vendor app sends 0x02 01 on start and 0x02 00 on exit; leaving the mode makes the mouse
        reload its config (confirmed 2026-11-08: DPI changed live). Nested uses share one session."""
        self._mode_depth = getattr(self, "_mode_depth", 0) + 1
        if self._mode_depth == 1:
            self._xfer(packet(CMD_DRIVER_MODE, 0, b"\x01"))
        try:
            yield
        finally:
            self._mode_depth -= 1
            if self._mode_depth == 0:
                self._xfer(packet(CMD_DRIVER_MODE, 0, b"\x00"))

    def write_mem(self, addr, data):
        """Writes inside driver mode and verifies by reading back."""
        with self.driver_mode():
            self._write_mem(addr, data)

    def _write_mem(self, addr, data):
        data = bytes(data)
        for off in range(0, len(data), 10):
            chunk = data[off:off + 10]
            r = self._xfer(packet(CMD_WRITE, addr + off, chunk), timeout_ms=800)
            if r is None:
                raise MouseAsleep("мышь не подтвердила запись")
        back = self.read_mem(addr, len(data))
        if back != data:
            raise HidError(f"проверка записи не прошла: {back.hex()} != {data.hex()}")

    # --- high level ------------------------------------------------------
    def battery(self):
        r = self._xfer(packet(CMD_MOUSE_STATUS))
        if r is None:
            return None
        # byte 7 was 01 on a cable and 00 over the radio — taken as "charging"
        return {"percent": r[6], "charging": r[7] == 1, "raw": r[5:10].hex(" ")}

    def read_state(self):
        m = self.read_mem(0, CONFIG_SIZE)
        poll_code = m[0x00]
        stages_n = m[0x02]
        stages = []
        for i in range(min(stages_n, MAX_STAGES)):
            lo, _y, hi, _c = m[0x0C + 4 * i: 0x10 + 4 * i]
            r, g, b, _ = m[0x2C + 4 * i: 0x30 + 4 * i]
            stages.append({"dpi": ((hi << 8) | lo) * 50 + 50, "color": f"#{r:02x}{g:02x}{b:02x}"})
        buttons = []
        for i, slot in enumerate(BUTTON_SLOTS):
            t, code, extra, _ = m[0x60 + 4 * i: 0x64 + 4 * i]
            bc = self._button_code(i, t, code)
            name = button_actions().get(bc) or ("Комбинация клавиш" if bc == "5:0" else f"код {t:02x} {code:02x} {extra:02x}")
            buttons.append({"slot": slot, "action": name, "code": bc, "editable": i in EDITABLE_SLOTS})
        lm, lr, lg, lb, lx, ly, _ = m[0xA0:0xA7]
        return {
            "polling_hz": POLLING.get(poll_code),
            "polling_code": poll_code,
            "polling_confirmed": poll_code in POLLING_CONFIRMED,
            "dpi_stages": stages,
            # 0x04 = stage the mouse loads after reading its config (confirmed 2026-11-08). The DPI button
            # on the mouse switches stages without updating this byte, so it can be stale.
            "active_stage": m[0x04] if (m[0x04] + m[0x05]) & 0xFF == 0x55 and m[0x04] < len(stages) else None,
            "buttons": buttons,
            "light_modes": LIGHT_MODES,
            "light": {"mode": lm, "mode_name": LIGHT_MODES.get(lm, f"режим {lm}"), "color": f"#{lr:02x}{lg:02x}{lb:02x}", "raw": m[0xA0:0xA7].hex(" ")},
            "raw": m.hex(),
        }

    def set_polling(self, hz):
        code = {v: k for k, v in POLLING.items()}.get(hz)
        if code not in POLLING_CONFIRMED:
            raise ValueError("пока разрешены только проверенные 1000 и 500 Гц")
        self.write_mem(0x00, pair(code))

    def _stage_count(self):
        n = self.read_mem(0x02, 2)
        if (n[0] + n[1]) & 0xFF != 0x55 or not 1 <= n[0] <= MAX_STAGES:
            raise HidError("не удалось прочитать число ступеней DPI")
        return n[0]

    def set_dpi(self, stage, dpi):
        """stage: 0-based index, or 'all'. Changing one stage also makes it active, otherwise the mouse
        would come back on the stage stored at 0x04 and the change would not be felt."""
        n = self._stage_count()
        stages = range(n) if stage == "all" else [stage]
        lo, hi = dpi_to_code(dpi)
        if any(not 0 <= s < n for s in stages):
            raise ValueError(f"ступень должна быть 1..{n}")
        with self.driver_mode():
            for s in stages:
                self.write_mem(0x0C + 4 * s, bytes([lo, lo, hi, (0x55 - (lo + lo + hi)) & 0xFF]))
            if stage != "all":
                self.write_mem(0x04, pair(stage))

    def set_active_stage(self, stage):
        n = self._stage_count()
        if not 0 <= stage < n:
            raise ValueError(f"ступень должна быть 1..{n}")
        self.write_mem(0x04, pair(stage))

    def set_dpi_color(self, stage, rgb):
        """Colour the mouse shows when switching to this DPI stage."""
        n = self._stage_count()
        if not 0 <= stage < n:
            raise ValueError(f"ступень должна быть 1..{n}")
        self.write_mem(0x2C + 4 * stage, quad(*rgb))

    def _button_code(self, slot, t, v):
        if t != MEDIA_TYPE:
            return f"{t}:{v}"
        d = self.read_mem(KEYDATA + 0x20 * slot, 8)
        if d[0] == 2 and d[1] == 0x82 and (sum(d[:7]) + d[7]) & 0xFF == 0x55:
            return f"m:{d[2] | d[3] << 8:04X}"
        return "5:0"

    def set_button(self, slot, code):
        """code from button_actions(): '1:8' = back, 'm:00CD' = play/pause, ..."""
        if slot not in EDITABLE_SLOTS:
            raise ValueError("эту кнопку менять нельзя")
        code = str(code)
        with self.driver_mode():
            if code.startswith("m:"):
                usage = int(code[2:], 16)
                if usage not in MEDIA_KEYS:
                    raise ValueError("неизвестная мультимедийная клавиша")
                lo, hi = usage & 0xFF, usage >> 8
                body = bytes([2, 0x82, lo, hi, 0x42, lo, hi])
                self.write_mem(KEYDATA + 0x20 * slot, body + bytes([(0x55 - sum(body)) & 0xFF]))
                self.write_mem(0x60 + 4 * slot, quad(MEDIA_TYPE, 0, 0))
            else:
                t, v = (int(x) for x in code.split(":"))
                if (t, v) not in BUTTON_NAMES:
                    raise ValueError("неизвестное действие")
                self.write_mem(0x60 + 4 * slot, quad(t, v, 0))

    def set_light(self, mode, rgb):
        if mode not in LIGHT_MODES:
            raise ValueError("неизвестный режим подсветки")
        cur = self.read_mem(0xA0, 7)
        extra = (cur[4], cur[5]) if (sum(cur[:6]) + cur[6]) & 0xFF == 0x55 else (0x09, 0x00)
        r, g, b = rgb
        body = bytes([mode, r, g, b, *extra])
        self.write_mem(0xA0, body + bytes([(0x55 - sum(body)) & 0xFF]))
