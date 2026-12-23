# Устройства: что известно

## Мышь Ardor Phantom Pro V2 (беспроводная)
- Донгл `3554:F52D` (Compx CX52650N), мышь по проводу `3554:F52E` (Compx CX52850), сенсор PAW3395.
- Фирменный софт: `C:\Program Files (x86)\Phantom_PRO_V2_wireless\Mouse Drive Beta.exe` (типовой драйвер Compx).
  `Config.ini` закодирован base64 (VID/PID/чипы). DPI 50–26000 шаг 50, 6 ступеней, 16 кнопок.
- Канал управления: интерфейс MI_01, коллекция COL05, usage page `0xFF02`,
  report ID `0x08`, input/output по 17 байт (1 байт ID + 16 данных).
- Протокол команд: **не подтверждён**, нужен захват USB.

## Клавиатура Ardor Wakizashi (87 клавиш)
- `0C45:8006` (Sonix), имя продукта «ARDOR Wakizashi».
- Фирменный софт: `C:\Program Files (x86)\ARDOR GAMING Katana&Wakizashi\DeviceDriver.exe`
  (+ `DeviceDriver.pdb` с символами). Работает через hidapi: `HidD_SetFeature` / `HidD_GetFeature`.
- Канал управления: MI_00, feature report ID 0, 65 байт (1 + 64). Открывается без прав доступа (access=0),
  `GetFeature` без предварительной команды возвращает нули.
- Ключевые функции в символах: `DriverComm::SetDeviceData`, `SetDeviceLightData`, `GetDeviceLightData`,
  `SetDeviceLCDData`, `ProtocolData::GetFlashKeyCode`.
- Протокол команд: **не подтверждён**, нужен захват USB.

## Прочее в системе
- `05AC:024F` «USB Dongle» — не Ardor (чужой донгл с VID Apple).
- `048D:5702` — ITE, подсветка материнской платы.
- fifine SC8 `3142:0C88` (софт fifine Genie), MCHOSE V9 Turbo+ `3837:600A`/`6008` (софт MCHOSE HUB).

## Инструменты
- `tools/hidcaps.py [vid_xxxx ...]` — список HID-коллекций и размеров репортов (только чтение).
- `tools/kb_getfeature.py` — чтение feature-репорта клавиатуры (только чтение).
