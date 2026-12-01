# Devices

[한국어](README.md) · **English**

Code that runs on the bike and on the bench: the Pi, its microcontrollers and the Jetson.

| Folder | What it is | Language | Build / test |
| --- | --- | --- | --- |
| [pi/](pi/README.en.md) | Sensor stream, inspection CLI and watchdog on each rider's Raspberry Pi | C | `make test-pi` |
| [pi-gps-api/](pi-gps-api/README.en.md) | Team location-sharing API the phone calls on the Pi | Python | `make test-python` |
| [esp32-radar/](esp32-radar/README.en.md) | LD2451 rear-radar firmware that reports to the Pi over BLE | C++ | PlatformIO (`tools/build.py`) |
| [stm32-display/](stm32-display/README.en.md) | Indoor display firmware fed by the Mac | C | `arm-none-eabi-gcc` (`make`) |
| [jetson-vision/](jetson-vision/README.en.md) | Jetson Nano YOLO object detection | Python | on the Jetson |

Each folder keeps its own README in Korean (`README.md`) and English (`README.en.md`).
