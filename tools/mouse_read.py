"""Read-only test: read N bytes of Phantom Pro V2 config memory via Compx cmd 0x08."""
import ctypes, ctypes.wintypes as wt, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hidcaps as hc
from kb_getfeature import find

k32 = hc.k32
k32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
k32.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
hc.hid.HidD_SetOutputReport.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.ULONG]

def packet(cmd, addr=0, data=b''):
    b = bytearray(17)
    b[0] = 0x08; b[1] = cmd; b[3] = addr >> 8; b[4] = addr & 0xFF; b[5] = len(data)
    b[6:6 + len(data)] = data
    b[16] = (0x55 - sum(b[:16])) & 0xFF
    return bytes(b)

def open_ctrl():
    path = next(find('vid_3554&pid_f52d&mi_01&col05'))
    h = k32.CreateFileW(path, 0xC0000000, 3, None, 3, 0, None)
    if h in (None, ctypes.c_void_p(-1).value):
        raise OSError(f'open failed, err={ctypes.GetLastError()}')
    return ctypes.c_void_p(h)

def xfer(h, pkt):
    n = wt.DWORD()
    if not k32.WriteFile(h, pkt, 17, ctypes.byref(n), None):
        raise OSError(f'write failed, err={ctypes.GetLastError()}')
    if os.environ.get('DBG'): print('sent', pkt.hex(' '), 'n=', n.value, flush=True)
    while True:
        buf = ctypes.create_string_buffer(17)
        if not k32.ReadFile(h, buf, 17, ctypes.byref(n), None):
            raise OSError(f'read failed, err={ctypes.GetLastError()}')
        r = buf.raw
        if os.environ.get('DBG'): print('got ', r.hex(' '), flush=True)
        if r[1] == pkt[1]:
            return r

def xfer_t(h, pkt, timeout=2.0):
    import threading
    res = {}
    t = threading.Thread(target=lambda: res.setdefault('r', xfer(h, pkt)), daemon=True)
    t.start(); t.join(timeout)
    return res.get('r')

if __name__ == '__main__':
    h = open_ctrl()
    for c in (0x03, 0x04):
        r = xfer_t(h, packet(c))
        print(f'cmd {c:02x}:', r.hex(' ') if r else 'TIMEOUT', flush=True)
        if not r: os._exit(1)
    try:
        for addr in range(0, 0xC0, 10):
            p = bytearray(packet(0x08, addr)); p[5] = 10; p[16] = (0x55 - sum(p[:16])) & 0xFF
            r = xfer_t(h, bytes(p))
            if not r: print(f'{addr:04x}: TIMEOUT'); os._exit(1)
            print(f'{addr:04x}: {r[6:16].hex(" ")}')
        r = xfer_t(h, packet(0x04))
        print('status 0x04:', r.hex(' '))
    finally:
        k32.CloseHandle(h)
