# Tools

[한국어](README.md) · **English**

Checking and testing without hardware. Nothing here runs in production.

| Folder | What it is | Language | Build / test |
| --- | --- | --- | --- |
| [argosctl/](argosctl/README.en.md) | Read-only Pi inspection from the Mac | Python | `make test-python` |
| [sensor-sim/](sensor-sim/README.en.md) | Simulated Pi readings for the phone (`argos-sensor-sim`) | Python | `make test-python` |
| [sim-stack/](sim-stack/README.en.md) | The whole Mac pipeline in isolation, fed by a simulated Pi | Docker | `./simctl start` |
| [ble/](../devices/pi/docs/BLE-DEVICE-LINKS.en.md) | Pins a Pi's rear-radar receiver to its registered device | Python | `make test-python` |

Each folder keeps its own README in Korean (`README.md`) and English (`README.en.md`).
