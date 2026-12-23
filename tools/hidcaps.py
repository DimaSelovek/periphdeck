"""List HID collections (usage page, report lengths) for given VID/PIDs. Read-only."""
import ctypes, ctypes.wintypes as wt, sys

hid = ctypes.WinDLL("hid")
setupapi = ctypes.WinDLL("setupapi")
k32 = ctypes.WinDLL("kernel32")

class GUID(ctypes.Structure):
    _fields_ = [("d1", wt.DWORD), ("d2", wt.WORD), ("d3", wt.WORD), ("d4", ctypes.c_ubyte * 8)]

class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("guid", GUID), ("flags", wt.DWORD), ("reserved", ctypes.c_void_p)]

class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Size", wt.ULONG), ("VendorID", wt.USHORT), ("ProductID", wt.USHORT), ("Version", wt.USHORT)]

class HIDP_CAPS(ctypes.Structure):
    _fields_ = [("Usage", wt.USHORT), ("UsagePage", wt.USHORT),
                ("InputReportByteLength", wt.USHORT), ("OutputReportByteLength", wt.USHORT),
                ("FeatureReportByteLength", wt.USHORT), ("Reserved", wt.USHORT * 17),
                ("rest", wt.USHORT * 10)]

class HIDP_VALUE_CAPS(ctypes.Structure):  # only need ReportID (offset 2)
    _fields_ = [("UsagePage", wt.USHORT), ("ReportID", ctypes.c_ubyte), ("pad", ctypes.c_ubyte * 69)]

setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), wt.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
k32.CreateFileW.restype = ctypes.c_void_p
k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p]
k32.CloseHandle.argtypes = [ctypes.c_void_p]
for f in ("HidD_GetAttributes", "HidD_GetPreparsedData", "HidD_FreePreparsedData", "HidD_GetProductString"):
    getattr(hid, f).argtypes = None

def report_ids(pp, kind):
    caps_fn = hid.HidP_GetValueCaps
    ids = set()
    for fn in (hid.HidP_GetButtonCaps, hid.HidP_GetValueCaps):
        n = wt.USHORT(64)
        arr = (HIDP_VALUE_CAPS * 64)()
        if fn(kind, arr, ctypes.byref(n), pp) == 0x110000:
            ids.update(arr[i].ReportID for i in range(n.value))
    return sorted(ids)

def main(filters):
    g = GUID(); hid.HidD_GetHidGuid(ctypes.byref(g))
    hdev = setupapi.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x12)
    i = 0
    while True:
        ifd = SP_DEVICE_INTERFACE_DATA(); ifd.cbSize = ctypes.sizeof(ifd)
        if not setupapi.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(g), i, ctypes.byref(ifd)):
            break
        i += 1
        need = wt.DWORD()
        setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), None, 0, ctypes.byref(need), None)
        buf = ctypes.create_string_buffer(need.value)
        ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
        setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), buf, need, None, None)
        path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
        if not any(f in path.lower() for f in filters):
            continue
        h = k32.CreateFileW(path, 0, 3, None, 3, 0, None)  # access=0: query only, no read/write
        if h in (None, ctypes.c_void_p(-1).value):
            print("  (cannot open)", path); continue
        pp = ctypes.c_void_p(); caps = HIDP_CAPS()
        if hid.HidD_GetPreparsedData(ctypes.c_void_p(h), ctypes.byref(pp)):
            hid.HidP_GetCaps(pp, ctypes.byref(caps))
            print(f"{path.split('#')[1]:<32} page=0x{caps.UsagePage:04X} usage=0x{caps.Usage:02X} "
                  f"in={caps.InputReportByteLength:<3} out={caps.OutputReportByteLength:<3} feat={caps.FeatureReportByteLength:<3} "
                  f"ids in={report_ids(pp,0)} out={report_ids(pp,1)} feat={report_ids(pp,2)}")
            hid.HidD_FreePreparsedData(pp)
        k32.CloseHandle(ctypes.c_void_p(h))

if __name__ == "__main__":
    main([a.lower() for a in sys.argv[1:]] or ["vid_"])
