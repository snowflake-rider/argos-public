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
    API -- "bicycle directions" --> OSRM
    Ingest <--> OSRM["OSRM<br/>bike-path map matching"]
    DB <--> API["API × 2<br/>behind Caddy"]
    API --> TTS["Qwen3-TTS<br/>spoken ride summary"]
  end
  Stream -- "GPS only, SSH tunnel" --> Broker
  Phone -- "rides · phone GPS · history<br/>(Tailscale)" --> API
  Phone -. "optional live sensor summaries" .-> API
  Web["signed-in web dashboard"] --> API
  Light["ride indicator light"] --> API
  STM32["STM32 display"] --> API
```

1. **Pi → Mac — GPS only.** Sent through JetStream; OSRM snaps it to bike paths.
2. **Pi → phone — every sensor.** Sent directly over UDP. The rear-radar warning depends on this path.
3. **Phone → Mac — rides.** Uploads start, pause and finish with the phone's GPS, and reads history back.

The [web dashboard](apps/web/README.en.md) shares ride recording with iOS. It shows the Pi track and satellite count and can request bicycle directions. Enable **Share live sensors** on the paired iPhone and keep Argos active to see UWB distance, radar target count and LoRa status. These summaries expire in memory and stay out of ride history.

## Components

> **This is the public copy.** Real ride GPS data, database backups and dumps, webcam
> recordings, Pi system backups, logs and validation records were removed from the commit
> history, and personal emails and the tailnet name were replaced with example values.
> Some record files that the docs point to are therefore not in this repository.

Every component lives in this one repository, grouped by where it runs. The former
separate `argos-*` repositories were moved in with their commit history and then removed.

```text
devices/        code that runs on the hardware
  pi/             sensor stream, inspection CLI, watchdog (C)
  pi-gps-api/     team location-sharing API on the Pi (Python)
  esp32-radar/    rear radar (LD2451) firmware (C++)
  stm32-display/  indoor display firmware (C)
  jetson-vision/  Jetson Nano YOLO object detection (Python)
apps/           what riders look at
  ios/            iPhone app (Swift)
  web/            ride recording, bike directions, team GPS and sensors (TypeScript)
  pi-dashboard/   Pi Qt dashboard prototype (C++)
server/         services on the Mac
  nats/ ingest/   broker, GPS ingest, map matching (Python)
  postgres/       database and schema (SQL)
  api/            central API used by the phone (Python)
  osrm/           Korean bicycle routing engine (Lua)
  qwen-tts/       "Argos Doraemon" spoken ride summary (Python, MLX)
  reverse-geocoding/ light/   STM32 feed, ride light (Python)
  grafana-cloud/ beszel/ network/ db-viewer/   monitoring and access
tools/          checking and testing without hardware
  argosctl/       read-only Pi inspection
  sensor-sim/     Pi simulator for the phone
  sim-stack/      the Mac pipeline in isolation
  ble/            pins a Pi's rear-radar receiver to its device
docs/           hardware/ (GPIO, RASPI, STM32), records/, presentation/
experiments/    work that is not part of the running system
```

| Group | README |
| --- | --- |
| Devices | [devices/](devices/README.en.md) |
| Apps | [apps/](apps/README.en.md) |
| Mac services | [server/](server/README.en.md) |
| Tools | [tools/](tools/README.en.md) |

## Building and testing

Run [`server/test-backend`](server/test-backend) to test the API and GPS ingestion together with a temporary database and broker.

`make test` runs every test suite that needs no hardware: the Pi C tests, the Python
services and tools, and the web app. `make help` lists the targets, including
`make ios` (simulator build) and `make check-links`. GitHub Actions runs the same
targets on every push and pull request. See [CONTRIBUTING](CONTRIBUTING.en.md) for
the layout rules.

## License

[Apache License 2.0](LICENSE).

## Documentation

| Document | Contents |
| --- | --- |
| [server/README.md](server/README.en.md) | Start, stop and status commands for each Mac service |
| [RASPI.md](docs/hardware/RASPI.en.md) · [GPIO.md](docs/hardware/GPIO.en.md) | Pi sensors and services, wiring |
| [STM32.md](docs/hardware/STM32.en.md) | STM32 firmware and display feed |
| [CONTRIBUTING](CONTRIBUTING.en.md) | Layout rules, tests, commits |
| [AGENTS.md](AGENTS.md) | Working rules and database notes |
