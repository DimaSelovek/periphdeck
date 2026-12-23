"""Minimal Windows HID access via hid.dll / setupapi (no third-party packages)."""
import ctypes
import ctypes.wintypes as wt

_hid = ctypes.WinDLL("hid")
_setup = ctypes.WinDLL("setupapi")
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
FILE_SHARE_RW = 3
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE = ctypes.c_void_p(-1).value
ERROR_IO_PENDING = 997
WAIT_OBJECT_0, WAIT_TIMEOUT = 0, 0x102


class GUID(ctypes.Structure):
    _fields_ = [("d1", wt.DWORD), ("d2", wt.WORD), ("d3", wt.WORD), ("d4", ctypes.c_ubyte * 8)]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("guid", GUID), ("flags", wt.DWORD), ("reserved", ctypes.c_void_p)]


class OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
                ("Offset", wt.DWORD), ("OffsetHigh", wt.DWORD), ("hEvent", ctypes.c_void_p)]


_setup.SetupDiGetClassDevsW.restype = ctypes.c_void_p
_setup.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, ctypes.c_void_p, wt.DWORD]
_setup.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), wt.DWORD,
                                               ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
_setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
                                                    ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD),
                                                    ctypes.c_void_p]
_setup.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
_k32.CreateFileW.restype = ctypes.c_void_p
_k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p]
_k32.CloseHandle.argtypes = [ctypes.c_void_p]
_k32.CreateEventW.restype = ctypes.c_void_p
_k32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, ctypes.c_void_p]
_k32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, ctypes.POINTER(OVERLAPPED)]
_k32.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, ctypes.POINTER(OVERLAPPED)]
_k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wt.DWORD]
_k32.WaitForSingleObject.restype = wt.DWORD
_k32.GetOverlappedResult.argtypes = [ctypes.c_void_p, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(wt.DWORD), wt.BOOL]
_k32.CancelIo.argtypes = [ctypes.c_void_p]
_k32.ResetEvent.argtypes = [ctypes.c_void_p]
_hid.HidD_SetFeature.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.ULONG]
_hid.HidD_GetFeature.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.ULONG]


def list_paths(*substrings):
    """Device interface paths of present HID collections containing all substrings (case-insensitive)."""
    subs = [s.lower() for s in substrings]
    g = GUID()
    _hid.HidD_GetHidGuid(ctypes.byref(g))
    info = _setup.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x12)  # PRESENT | DEVICEINTERFACE
    out, i = [], 0
    try:
        while True:
            ifd = SP_DEVICE_INTERFACE_DATA()
            ifd.cbSize = ctypes.sizeof(ifd)
            if not _setup.SetupDiEnumDeviceInterfaces(info, None, ctypes.byref(g), i, ctypes.byref(ifd)):
                break
            i += 1
            need = wt.DWORD()
            _setup.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(ifd), None, 0, ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(need.value)
            ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if _setup.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(ifd), buf, need, None, None):
                path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                if all(s in path.lower() for s in subs):
                    out.append(path)
    finally:
        _setup.SetupDiDestroyDeviceInfoList(info)
    return out


class HidError(OSError):
    pass


class HidDevice:
    """One HID collection. access=0 is enough for feature reports on keyboard collections."""

    def __init__(self, path, read_write=True):
        access = (GENERIC_READ | GENERIC_WRITE) if read_write else 0
        h = _k32.CreateFileW(path, access, FILE_SHARE_RW, None, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
        if h in (None, INVALID_HANDLE):
            raise HidError(f"cannot open HID device (err {ctypes.get_last_error()})")
        self.h = ctypes.c_void_p(h)
        self.ev = ctypes.c_void_p(_k32.CreateEventW(None, True, False, None))
        self.path = path

    def close(self):
        if self.h:
            _k32.CancelIo(self.h)
            _k32.CloseHandle(self.h)
            _k32.CloseHandle(self.ev)
            self.h = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _io(self, fn, buf, size, timeout_ms):
        ov = OVERLAPPED()
        ov.hEvent = self.ev
        _k32.ResetEvent(self.ev)
        if not fn(self.h, buf, size, None, ctypes.byref(ov)):
            err = ctypes.get_last_error()
            if err != ERROR_IO_PENDING:
                raise HidError(f"I/O failed (err {err})")
        if _k32.WaitForSingleObject(self.ev, timeout_ms) != WAIT_OBJECT_0:
            _k32.CancelIo(self.h)
            n = wt.DWORD()
            _k32.GetOverlappedResult(self.h, ctypes.byref(ov), ctypes.byref(n), True)  # wait for cancel to land
            return None
        n = wt.DWORD()
        if not _k32.GetOverlappedResult(self.h, ctypes.byref(ov), ctypes.byref(n), False):
            raise HidError(f"I/O failed (err {ctypes.get_last_error()})")
        return n.value

    def write(self, data, timeout_ms=1000):
        buf = ctypes.create_string_buffer(bytes(data), len(data))
        if self._io(_k32.WriteFile, buf, len(data), timeout_ms) is None:
            raise HidError("write timeout")

    def read(self, size, timeout_ms=500):
        """Returns bytes, or None on timeout."""
        buf = ctypes.create_string_buffer(size)
        n = self._io(_k32.ReadFile, buf, size, timeout_ms)
        return None if n is None else buf.raw[:n]

    def set_feature(self, data):
        buf = ctypes.create_string_buffer(bytes(data), len(data))
        if not _hid.HidD_SetFeature(self.h, buf, len(data)):
            raise HidError(f"SetFeature failed (err {ctypes.get_last_error()})")

    def get_feature(self, report_id, size):
        buf = ctypes.create_string_buffer(size)
        buf[0] = report_id
        if not _hid.HidD_GetFeature(self.h, buf, size):
            raise HidError(f"GetFeature failed (err {ctypes.get_last_error()})")
        return buf.raw
