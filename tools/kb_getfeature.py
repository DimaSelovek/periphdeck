"""Read-only: HidD_GetFeature on Wakizashi MI_00 (feature report 0, 65 bytes)."""
import ctypes, ctypes.wintypes as wt, sys
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hidcaps as hc

def find(sub):
    g = hc.GUID(); hc.hid.HidD_GetHidGuid(ctypes.byref(g))
    h = hc.setupapi.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x12); i = 0
    while True:
        ifd = hc.SP_DEVICE_INTERFACE_DATA(); ifd.cbSize = ctypes.sizeof(ifd)
        if not hc.setupapi.SetupDiEnumDeviceInterfaces(h, None, ctypes.byref(g), i, ctypes.byref(ifd)): return
        i += 1; need = wt.DWORD()
        hc.setupapi.SetupDiGetDeviceInterfaceDetailW(h, ctypes.byref(ifd), None, 0, ctypes.byref(need), None)
        buf = ctypes.create_string_buffer(need.value); ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8
        hc.setupapi.SetupDiGetDeviceInterfaceDetailW(h, ctypes.byref(ifd), buf, need, None, None)
        p = ctypes.wstring_at(ctypes.addressof(buf) + 4)
        if sub in p.lower(): yield p

if __name__ == '__main__':
  for p in find(sys.argv[1] if len(sys.argv) > 1 else 'vid_0c45&pid_8006&mi_00'):
      h = hc.k32.CreateFileW(p, 0, 3, None, 3, 0, None)
      buf = (ctypes.c_ubyte * 65)()
      ok = hc.hid.HidD_GetFeature(ctypes.c_void_p(h), buf, 65)
      print(p.split('#')[1], 'ok' if ok else f'fail err={ctypes.GetLastError()}')
      if ok:
          b = bytes(buf)
          for o in range(0, 65, 16): print(f'  {o:02x}: ' + ' '.join(f'{x:02x}' for x in b[o:o+16]))
      hc.k32.CloseHandle(ctypes.c_void_p(h))
