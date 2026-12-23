"""Windows "Listen to this device" (mic properties -> Listen) for the fifine SC8 microphone.

Plays the microphone through any output device (e.g. the MCHOSE headset) instead of the SC8's own
hardware monitor. Same setting as in the Sound control panel; it is written through the undocumented
IPolicyConfig interface (what mmsys.cpl uses), so no admin rights are needed.
  {24dbb0fc-9311-4b3d-9cf0-18ff155639d4},0  target render endpoint id (VT_LPWSTR, empty = default device)
  {24dbb0fc-9311-4b3d-9cf0-18ff155639d4},1  listen on/off (VT_BOOL)
"""
import ctypes
import ctypes.wintypes as wt

from audio_fx import (CLSCTX_ALL, CLSID_MMDeviceEnumerator, GUID, IID_IMMDeviceEnumerator, PKEY_Device_FriendlyName,
                      PROPERTYKEY, PROPVARIANT, VT_LPWSTR, _method, _release, ole32)

MIC_MATCH = "fifine SC8"
LISTEN = "{24dbb0fc-9311-4b3d-9cf0-18ff155639d4}"
VT_BOOL = 11
eRender, eCapture = 0, 1
CLSID_PolicyConfig = GUID.of("{870af99c-171d-4f9e-af0d-e63df40c2bc9}")
IID_IPolicyConfig = GUID.of("{f8679f50-850a-41cf-9c72-430f290290c8}")
ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]


class Unavailable(Exception):
    pass


def _endpoints(flow):
    """[(id, name)] of active endpoints."""
    ole32.CoInitializeEx(None, 0)
    enum, coll, res = ctypes.c_void_p(), ctypes.c_void_p(), []
    ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                           ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enum))
    try:
        _method(enum, 3, ctypes.c_int, wt.DWORD, ctypes.POINTER(ctypes.c_void_p))(enum, flow, 1, ctypes.byref(coll))
        n = wt.UINT()
        _method(coll, 3, ctypes.POINTER(wt.UINT))(coll, ctypes.byref(n))
        for i in range(n.value):
            dev, props, pid = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            _method(coll, 4, wt.UINT, ctypes.POINTER(ctypes.c_void_p))(coll, i, ctypes.byref(dev))
            try:
                _method(dev, 5, ctypes.POINTER(ctypes.c_void_p))(dev, ctypes.byref(pid))  # GetId
                dev_id = ctypes.wstring_at(pid.value)
                ole32.CoTaskMemFree(pid)
                _method(dev, 4, wt.DWORD, ctypes.POINTER(ctypes.c_void_p))(dev, 0, ctypes.byref(props))
                pv = PROPVARIANT()
                _method(props, 5, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(
                    props, ctypes.byref(PKEY_Device_FriendlyName), ctypes.byref(pv))
                name = ctypes.wstring_at(pv.val) if pv.vt == VT_LPWSTR else dev_id
                ole32.PropVariantClear(ctypes.byref(pv))
                res.append((dev_id, name))
            finally:
                _release(props)
                _release(dev)
    finally:
        _release(coll)
        _release(enum)
    return res


def outputs():
    return [{"id": i, "name": n} for i, n in _endpoints(eRender)]


def _mic_id():
    for i, n in _endpoints(eCapture):
        if MIC_MATCH in n:
            return i
    raise Unavailable("микрофон fifine SC8 не найден среди устройств записи")


def _policy():
    pc = ctypes.c_void_p()
    ole32.CoCreateInstance(ctypes.byref(CLSID_PolicyConfig), None, CLSCTX_ALL, ctypes.byref(IID_IPolicyConfig), ctypes.byref(pc))
    return pc


_GET = (ctypes.c_wchar_p, wt.BOOL, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))


def get():
    """{'on': bool, 'target': endpoint id or '' (default device)}"""
    mic, pc = _mic_id(), _policy()
    try:
        out = {}
        for pid in (0, 1):
            pv = PROPVARIANT()
            key = PROPERTYKEY(GUID.of(LISTEN), pid)
            try:
                _method(pc, 11, *_GET)(pc, mic, False, ctypes.byref(key), ctypes.byref(pv))  # GetPropertyValue
            except OSError:
                pass
            if pid == 0:
                out["target"] = ctypes.wstring_at(pv.val) if pv.vt == VT_LPWSTR and pv.val else ""
            else:
                out["on"] = pv.vt == VT_BOOL and (pv.val & 0xFFFF) != 0
            ole32.PropVariantClear(ctypes.byref(pv))
        return out
    finally:
        _release(pc)


def set_listen(on, target=None):
    """Turn listening on/off; target = render endpoint id ('' = default device), None = keep."""
    mic, pc = _mic_id(), _policy()
    try:
        if target is not None:
            if target and target not in {i for i, _ in _endpoints(eRender)}:
                raise ValueError("нет такого устройства вывода")
            buf = ctypes.create_unicode_buffer(target)
            pv = PROPVARIANT()
            pv.vt, pv.val = VT_LPWSTR, ctypes.addressof(buf)
            _method(pc, 12, *_GET)(pc, mic, False, ctypes.byref(PROPERTYKEY(GUID.of(LISTEN), 0)), ctypes.byref(pv))
        pv = PROPVARIANT()
        pv.vt, pv.val = VT_BOOL, 0xFFFF if on else 0
        _method(pc, 12, *_GET)(pc, mic, False, ctypes.byref(PROPERTYKEY(GUID.of(LISTEN), 1)), ctypes.byref(pv))
    finally:
        _release(pc)
