"""Start Devices with Windows: HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run, value "Devices".
No admin rights needed. With start_hidden the app starts in the tray (--tray)."""
import os
import sys
import winreg

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "Devices"


def command(start_hidden):
    if getattr(sys, "frozen", False):
        cmd = f'"{sys.executable}"'
    else:  # running from source: pythonw, no console window
        exe = sys.executable.replace("python.exe", "pythonw.exe")
        cmd = f'"{exe}" "{os.path.abspath(sys.argv[0])}"'
    return cmd + (" --tray" if start_hidden else "")


def enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            winreg.QueryValueEx(k, VALUE)
        return True
    except OSError:
        return False


def set(on, start_hidden=True):  # noqa: A001
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, command(start_hidden))
        else:
            try:
                winreg.DeleteValue(k, VALUE)
            except FileNotFoundError:
                pass
