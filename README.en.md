<div align="center">

[Русский](README.md) · **English**

<img src="app/ui/img/icon.png" width="100" alt="PeriphDeck icon">

# PeriphDeck

**One deck for different devices. Built for Windows.**

A local peripheral control center with a Material Expressive interface.

![Windows 11](https://img.shields.io/badge/Windows-11-8AAEFF?style=flat-square&logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-Device%20control-B5E1C1?style=flat-square&logo=python&logoColor=black)
![Status](https://img.shields.io/badge/Status-Experimental-F2D1A0?style=flat-square)

</div>

## Overview

PeriphDeck (formerly Devices) brings peripherals from different manufacturers into one desktop interface. Lighting, DPI, audio, equalizer, profiles, battery status and tray actions work locally without requiring a cloud account.

This is an **experimental project for a specific collection of hardware**, not a universal replacement for vendor software. Each additional model needs its own adapter and testing on real hardware.

## Supported hardware

| Model | Features | Adapter |
|---|---|---|
| **Ardor Phantom Pro V2** | Battery, DPI stages and colors, 500/1000 Hz polling, lighting | [mouse_phantom.py](app/mouse_phantom.py) |
| **Ardor Wakizashi (87-key)** | 20 lighting effects, color, brightness, speed and per-key lighting | [keyboard_wakizashi.py](app/keyboard_wakizashi.py) |
| **MCHOSE V9 Turbo+** | Dock lighting, 10-band EQ and virtual 7.1 through Windows | [mchose_v9.py](app/mchose_v9.py), [audio_fx.py](app/audio_fx.py) |
| **FIFINE AmpliGame SC8** | Microphone controls, monitoring, voice effects, EQ and RGB* | [fifine_sc8.py](app/fifine_sc8.py) |
| **Samsung Galaxy Watch5** | Connects to the separate local Watchmaker watch-face project | [watch_bridge.py](app/watch_bridge.py) |
| **Android TV / projector running GugelGPT TV** | Integrates with the local launcher customization studio | [projector_bridge.py](app/projector_bridge.py) |

\* Some peripherals do not report their current settings back, so the app remembers the last values it sent. Features depend on firmware and drivers. Watchmaker and GugelGPT TV are separate projects; their source and binaries are not bundled here.

Also includes device profiles, battery indicators, synchronized lighting, music-reactive lighting, local settings, and a system tray.

## Quick start

**Requirements:** Windows 11, Python 3, and WebView2 for desktop mode. Connect a supported device.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app/server.py --read-only
```

Start in read-only mode to check compatibility. When ready, launch without `--read-only` to control your devices. Close conflicting vendor apps before writing settings.

- `--browser`: use a browser instead of a separate window.
- Local UI: `http://127.0.0.1:8765/`.
- Optional integrations: set `WATCHMAKER_DIR` and `GUGELGPT_TV_DIR` to your own local checkouts.

## Adapting PeriphDeck to your hardware using Claude Code or Codex

1. Clone the repository and open it in Claude Code or Codex.
2. Provide the exact peripheral model, connection type (USB/dongle) and features you need. Start by asking the agent to read public documentation and identify VID/PID and interfaces locally.
3. Build a separate adapter using existing files in `app/` and protocol notes in `docs/`. Implement detection and read-only state first, then the UI.
4. Only after verifying reads, add **documented, reversible** settings writes. Change one value at a time, save the original, and verify that it can be restored. Do not guess write commands or modify firmware. Never publish raw USB captures, serial numbers, personal data or tokens.

**Copy this prompt into Claude Code or Codex:**

```text
Review PeriphDeck. I want to add support for [BRAND, EXACT MODEL,
HARDWARE REVISION] with [DESIRED FEATURES].

First inspect the existing adapters in app/ and docs/.
Find public vendor documentation and identify VID/PID locally.
Do not write to the device or modify firmware. Do not collect
other people's data or keyboard input.

Implement a separate adapter and a safe read-only mode.
Add a device card to the Material UI, useful errors, relevant
settings, and tests with mock devices.
Test real read-only behavior on the specified device.
Add write commands separately only for a verified protocol,
with my approval and a way to restore original settings.
Update the compatibility table and README.
Do not break existing device support.
```

## Structure

- `app/` — Python hardware adapters, local server, interface and tray.
- `app/ui/` — UI, illustrations, and Roboto font with its OFL license.
- `docs/` — protocol notes for supported models.
- `tools/` — optional local diagnostics, not required for normal use.

## Building an EXE (optional)

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe tools/make_icon.py
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed --name PeriphDeck --icon app/icon.ico --distpath dist --workpath build --specpath build --paths app --hidden-import pystray._win32 --hidden-import pyaudiowpatch --add-data "app/ui;ui" app/server.py
```

Internal application and settings paths may still use the name Devices for compatibility. This public source release does not include private settings, USB captures, keys or prebuilt EXEs. Product photos were replaced with original generic vector illustrations.

## Status

Independent, unofficial project. Not affiliated with any listed manufacturer. Adapters were based on protocol investigation and local testing with these specific devices, not guaranteed compatibility with other hardware revisions.

