<div align="center">

# 🚴 Argos

**A bicycle IoT system that lets two riders see each other's position and the cars coming up behind them**

[한국어](README.md) · **English**


![C](https://img.shields.io/badge/C-A8B9CC?style=flat-square&logo=c&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![Swift](https://img.shields.io/badge/Swift-F05138?style=flat-square&logo=swift&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?style=flat-square&logo=flask&logoColor=white)
![Protobuf](https://img.shields.io/badge/Protobuf-4285F4?style=flat-square&logo=google&logoColor=white)

![Raspberry Pi](https://img.shields.io/badge/Raspberry%20Pi-A22846?style=flat-square&logo=raspberrypi&logoColor=white)
![STM32](https://img.shields.io/badge/STM32-03234B?style=flat-square&logo=stmicroelectronics&logoColor=white)
![iOS](https://img.shields.io/badge/iOS-000000?style=flat-square&logo=apple&logoColor=white)
![LoRa](https://img.shields.io/badge/LoRa%20·%20UWB%20·%20Radar-00A3E0?style=flat-square)

![NATS JetStream](https://img.shields.io/badge/NATS%20JetStream-27AAE1?style=flat-square&logo=natsdotio&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![TimescaleDB](https://img.shields.io/badge/TimescaleDB-FDB515?style=flat-square&logo=timescale&logoColor=black)
![OSRM](https://img.shields.io/badge/OSRM-7EBC6F?style=flat-square&logo=openstreetmap&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white)
![Caddy](https://img.shields.io/badge/Caddy-1F88C0?style=flat-square&logo=caddy&logoColor=white)
![Tailscale](https://img.shields.io/badge/Tailscale-242424?style=flat-square&logo=tailscale&logoColor=white)
![Grafana](https://img.shields.io/badge/Grafana-F46800?style=flat-square&logo=grafana&logoColor=white)

</div>

One Raspberry Pi on each bike and one iPhone on the handlebars. The Pi reads GPS,
the distance to the other rider (UWB), the rear radar and LoRa; the Mac stores
each ride and serves it back to the phone.

| Rider | Pi | Phone |
| --- | --- | --- |
| 1 · **KHS** | `pi0805` | `iphone08` |
| 2 · **LJH** | `pi2305` | `iphone23` |

## Data flow

```mermaid
flowchart LR
  subgraph Bike["Bike (one per rider)"]
    Sensors["GPS · UWB · rear radar · LoRa"] --> Stream["argos-sensor-stream<br/>(Pi, one C process)"]
    Stream -- "UDP, every sensor value" --> Phone["iPhone app"]
  end
  subgraph Mac
    Broker["NATS JetStream"] --> Ingest["argos-ingest"]
    Ingest --> DB[("PostgreSQL<br/>argos")]
    Ingest <--> OSRM["OSRM<br/>bike-path map matching"]
    DB <--> API["API × 2<br/>behind Caddy"]
    API --> TTS["Qwen3-TTS<br/>spoken ride summary"]
  end
  Stream -- "GPS only, SSH tunnel" --> Broker
  Phone -- "rides · phone GPS · history<br/>(Tailscale)" --> API
  Light["ride indicator light"] --> API
  STM32["STM32 display"] --> API
```

1. **Pi → Mac — GPS only.** Sent through JetStream; OSRM snaps it to bike paths.
2. **Pi → phone — every sensor.** Sent directly over UDP. The rear-radar warning depends on this path.
3. **Phone → Mac — rides.** Uploads start, pause and finish with the phone's GPS, and reads history back.

The Pi only sends. Everything that stores or serves data runs on the Mac.

## Components

> **This is the public copy.** Real ride GPS data, database backups and dumps, webcam
> recordings, Pi system backups, logs and validation records were removed from the commit
> history, and personal emails and the tailnet name were replaced with example values.
> Some record files that the docs point to are therefore not in this repository.

Every component lives in this one repository. The former separate `argos-*`
repositories were moved into these folders with their commit history and the original repositories were removed.

| Folder | What it is | Language |
| --- | --- | --- |
| [argos-pi/](argos-pi/) | Sensor stream, inspection CLI, watchdog | C |
| [gps-api/](gps-api/) | Team location-sharing API on the Pi | Python |
| [argos-ios/](argos-ios/) | iPhone app | Swift |
| [argos-stm32/](argos-stm32/) | Indoor display firmware | C |
| [argos-osrm/](argos-osrm/) | Korean bicycle routing engine | Lua |
| [argos-esp32/](argos-esp32/) | Rear radar (LD2451) ESP32 firmware | C++ |
| [argos-nano/](argos-nano/) | Jetson Nano YOLO object detection (Pi receiver removed on 2026-10-12) | Python |
| [argos-webapp/](argos-webapp/) | Web app: route planning, live team GPS | TypeScript |
| [argos-pi-dashboard/](argos-pi-dashboard/) | Pi Qt dashboard prototype | C++ |
| [argos-presentation/](argos-presentation/) | Slides and Q&A preparation | HTML |
| [mac-server/nats/](mac-server/nats/) · [ingest/](mac-server/ingest/) | Broker, GPS ingest, map matching | Python |
| [mac-server/postgres/](mac-server/postgres/) | Database and schema | SQL |
| [mac-server/api/](mac-server/api/) | Central API used by the phone | Python |
| [mac-server/qwen-tts/](mac-server/qwen-tts/) | "Argos Doraemon" spoken ride summary | Python (MLX) |
| [mac-server/reverse-geocoding/](mac-server/reverse-geocoding/) · [light/](mac-server/light/) | STM32 feed, light that turns on during a ride | Python |

Checking and testing without hardware:
[argosctl](mac-server/argosctl/) (read-only Pi inspection) ·
[sim-stack](mac-server/sim-stack/) (runs the Mac pipeline in isolation) ·
[argos-sensor-sim](mac-server/argos-sensor-sim/) (Pi simulator for the phone)

## Documentation

| Document | Contents |
| --- | --- |
| [mac-server/README.md](mac-server/README.en.md) | Start, stop and status commands for each Mac service |
| [RASPI.md](RASPI.en.md) · [GPIO.md](GPIO.en.md) | Pi sensors and services, wiring |
| [STM32.md](STM32.en.md) | STM32 firmware and display feed |
| [AGENTS.md](AGENTS.md) | Working rules and database notes |
