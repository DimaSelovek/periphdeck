"""C-Media effects of the MCHOSE V9 Turbo+ (APO CmApoIce.dll running inside the Windows audio engine).

MCHOSE HUB changes EQ / virtual 7.1 through C-Media's libs/osConfLib.dll, which uses the Windows 11 API
IAudioSystemEffectsPropertyStore: IMMDevice::Activate with a VT_CLSID "property store context", then the *user*
property store. Windows notifies the APO (APO_NOTIFICATION_TYPE_SYSTEM_EFFECTS_PROPERTY_CHANGE), so changes apply
live. No admin rights needed.

The contexts were found 2026-11-08 by trying every GUID-looking constant in osConfLib.dll:
  {4c6c316b-c24f-421c-a266-690540cabd11}  EQ:        {bd341ffb...},0 enabled, ,1..10 band gain in dB
  {9c97fb8f-7c45-4ef3-a5a8-67d0ac630e8f}  surround:  {c020cdbf...},0 virtual 7.1 on/off
  {c31a35a5-22ec-425e-9b74-b64700f067da}  other settings ({5e96e4d9...}), not used yet
Keys were matched to MCHOSE HUB controls by watching them change while the user moved the controls.
"""
import ctypes
import ctypes.wintypes as wt
import uuid

ole32 = ctypes.OleDLL("ole32")
ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wt.DWORD]
ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
ole32.PropVariantClear.argtypes = [ctypes.c_void_p]

CLSCTX_ALL = 0x17
STGM_READ, STGM_READWRITE = 0, 2
DEVICE_STATE_ACTIVE = 1
eRender = 0
VT_I4, VT_UI4, VT_LPWSTR, VT_CLSID = 3, 19, 31, 72

CTX_EQ = "{4c6c316b-c24f-421c-a266-690540cabd11}"
CTX_SURROUND = "{9c97fb8f-7c45-4ef3-a5a8-67d0ac630e8f}"
EQ_GUID = "{bd341ffb-9fd1-4ed4-8159-7999d546ea8a}"
SURROUND_GUID = "{c020cdbf-756f-4b6d-9031-be6e20cf1c9f}"
EQ_BANDS = 10
EQ_MIN, EQ_MAX = -12, 12
NAME_MATCH = "MCHOSE V9"
EQ_PRESETS = {  # shared by the app page and the tray menu
    "Ровный": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0], "Бас": [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
    "Игры (шаги)": [-2, -1, 0, 0, 1, 3, 5, 5, 3, 1], "Музыка": [4, 3, 1, 0, -1, 0, 1, 2, 3, 3],
    "Кино": [5, 4, 2, 0, 0, 1, 2, 2, 1, 0], "Голос": [-3, -2, -1, 1, 3, 4, 4, 2, 0, -2],
}


def preset_of(gains):
    return next((n for n, v in EQ_PRESETS.items() if v == list(gains)), None)


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    @classmethod
    def of(cls, s):
        g = cls()
        ctypes.memmove(g.data, uuid.UUID(s).bytes_le, 16)
        return g


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wt.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("val", ctypes.c_longlong), ("val2", ctypes.c_longlong)]


CLSID_MMDeviceEnumerator = GUID.of("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
IID_IMMDeviceEnumerator = GUID.of("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
IID_IAudioSystemEffectsPropertyStore = GUID.of("{302AE7F9-D7E0-43E4-971B-1F8293613D2A}")
PKEY_Device_FriendlyName = PROPERTYKEY(GUID.of("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 14)


def _method(ptr, index, *argtypes):
    """COM vtable call; HRESULT failures raise OSError."""
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release(ptr):
    if ptr:
        vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(vtbl[2])(ptr)


class Unavailable(Exception):
    pass


class HeadsetFx:
    """with HeadsetFx() as fx: fx.read(); fx.set_eq([...]); fx.set_surround(True)"""

    def __enter__(self):
        ole32.CoInitializeEx(None, 0)  # S_FALSE / RPC_E_CHANGED_MODE are fine
        self._ptrs, self._fxs = [], {}
        enum = ctypes.c_void_p()
        ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                               ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enum))
        self._ptrs.append(enum)
        self.device = self._find_endpoint(enum)
        return self

    def __exit__(self, *a):
        for p in list(self._fxs.values()) + list(reversed(self._ptrs)):
            _release(p)

    def _find_endpoint(self, enum):
        coll = ctypes.c_void_p()
        _method(enum, 3, ctypes.c_int, wt.DWORD, ctypes.POINTER(ctypes.c_void_p))(
            enum, eRender, DEVICE_STATE_ACTIVE, ctypes.byref(coll))  # EnumAudioEndpoints
        self._ptrs.append(coll)
        count = wt.UINT()
        _method(coll, 3, ctypes.POINTER(wt.UINT))(coll, ctypes.byref(count))
        for i in range(count.value):
            dev = ctypes.c_void_p()
            _method(coll, 4, wt.UINT, ctypes.POINTER(ctypes.c_void_p))(coll, i, ctypes.byref(dev))
            props = ctypes.c_void_p()
            _method(dev, 4, wt.DWORD, ctypes.POINTER(ctypes.c_void_p))(dev, STGM_READ, ctypes.byref(props))
            pv = PROPVARIANT()
            _method(props, 5, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(
                props, ctypes.byref(PKEY_Device_FriendlyName), ctypes.byref(pv))
            name = ctypes.wstring_at(pv.val) if pv.vt == VT_LPWSTR else ""
            ole32.PropVariantClear(ctypes.byref(pv))
            _release(props)
            if NAME_MATCH in name:
                self._ptrs.append(dev)
                return dev
            _release(dev)
        raise Unavailable("наушники MCHOSE не найдены среди активных устройств вывода")

    def _effects(self, context):
        """IAudioSystemEffectsPropertyStore of one C-Media APO (one property-store context)."""
        if context not in self._fxs:
            ctx = GUID.of(context)
            param = PROPVARIANT()
            param.vt = VT_CLSID
            param.val = ctypes.addressof(ctx)
            fxs = ctypes.c_void_p()
            _method(self.device, 3, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(PROPVARIANT), ctypes.POINTER(ctypes.c_void_p))(
                self.device, ctypes.byref(IID_IAudioSystemEffectsPropertyStore), CLSCTX_ALL, ctypes.byref(param), ctypes.byref(fxs))
            self._fxs[context] = fxs
        return self._fxs[context]

    def _store(self, context, access):
        st = ctypes.c_void_p()
        fxs = self._effects(context)
        _method(fxs, 4, wt.DWORD, ctypes.POINTER(ctypes.c_void_p))(fxs, access, ctypes.byref(st))  # OpenUserPropertyStore
        return st

    @staticmethod
    def _get(st, guid, pid):
        key = PROPERTYKEY(GUID.of(guid), pid)
        pv = PROPVARIANT()
        _method(st, 5, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(st, ctypes.byref(key), ctypes.byref(pv))
        return ctypes.c_int32(pv.val & 0xFFFFFFFF).value if pv.vt in (VT_I4, VT_UI4) else None

    @staticmethod
    def _set(st, guid, pid, value):
        key = PROPERTYKEY(GUID.of(guid), pid)
        pv = PROPVARIANT()
        pv.vt = VT_UI4  # stored as DWORD; negative gains as two's complement, as MCHOSE HUB does
        pv.val = value & 0xFFFFFFFF
        _method(st, 6, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(st, ctypes.byref(key), ctypes.byref(pv))

    def _read(self, context, items):
        st = self._store(context, STGM_READ)
        try:
            return [self._get(st, g, p) for g, p in items]
        finally:
            _release(st)

    def _write(self, context, items):
        st = self._store(context, STGM_READWRITE)
        try:
            for guid, pid, value in items:
                self._set(st, guid, pid, value)
            _method(st, 7)(st)  # Commit
        finally:
            _release(st)

    def read(self):
        eq = self._read(CTX_EQ, [(EQ_GUID, i) for i in range(EQ_BANDS + 1)])
        surround = self._read(CTX_SURROUND, [(SURROUND_GUID, 0)])[0]
        return {"eq_enabled": eq[0] == 1, "eq": eq[1:], "surround": surround == 1}

    def set_eq(self, gains, enabled=True):
        gains = [int(g) for g in gains]
        if len(gains) != EQ_BANDS or any(not EQ_MIN <= g <= EQ_MAX for g in gains):
            raise ValueError(f"нужно {EQ_BANDS} полос от {EQ_MIN} до {EQ_MAX} дБ")
        self._write(CTX_EQ, [(EQ_GUID, 0, 1 if enabled else 0)] + [(EQ_GUID, i + 1, g) for i, g in enumerate(gains)])

    def set_surround(self, on):
        self._write(CTX_SURROUND, [(SURROUND_GUID, 0, 1 if on else 0)])
