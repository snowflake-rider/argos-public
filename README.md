# Argos

Two riders, each with a Raspberry Pi on the bicycle and an iPhone on the
handlebar. The Pi reads GPS, the distance to the other rider (UWB), a rear radar
and a LoRa radio. A Mac stores the rides and serves them back to the phones.
Rider 1 uses `pi0805`; Rider 2 uses `pi2305` (replaced `pi2304` on 2026-10-12).
Historical records keep the device that recorded them.

This file is the map: what runs where, how data moves, and which folder holds
the code. [AGENTS.md](AGENTS.md) holds the working rules and the detailed
database notes.

## How data moves

```mermaid
flowchart LR
  subgraph Bike["Bicycle (one per rider)"]
    Sensors["GPS · UWB · rear radar · LoRa"] --> Stream["argos-sensor-stream<br/>(Pi, one C process)"]
    Stream -- "UDP, every reading" --> Phone["iPhone app"]
  end
  subgraph Mac
    Broker["NATS JetStream"] --> Ingest["argos-ingest"]
    Ingest --> DB[("PostgreSQL<br/>argos")]
    Ingest <--> OSRM["OSRM<br/>bicycle map matching"]
    DB <--> API["API × 2<br/>behind Caddy"]
    API --> TTS["Qwen3-TTS<br/>ride narration"]
  end
  Stream -- "GPS only, SSH tunnel" --> Broker
  Phone -- "rides, phone GPS, history<br/>(Tailscale)" --> API
  Light["Ride light"] --> API
  STM32["STM32 display feed"] --> API
```

Three paths, and nothing else:

1. **Pi to Mac: GPS only.** The Pi sends each GPS reading as a protobuf message
   to JetStream and retries from memory until the broker acknowledges it.
   `argos-ingest` writes it to `app.gps_points`, then asks OSRM to snap
   consecutive fixes to the bicycle network and stores those as extra rows
   (`is_raw=false`).
2. **Pi to phone: every sensor.** The Pi pushes its latest GPS, UWB, radar and
   LoRa readings to the rider's phone as UDP datagrams. Rear-radar warnings
   depend on this path, so it never goes through the Mac.
3. **Phone to Mac: rides.** The app starts, pauses and finishes a ride through
   the API, uploads its own GPS during the ride, and reads ride history back.
   “아르고스 도라에몽” sends the current ride totals for a Korean summary,
   synthesized by Qwen3-TTS on the Mac and played by the phone.

The Pis only send. Everything that stores or serves data runs on the Mac.

## Where the code is

| Folder | What it is | Language | Start reading at |
| --- | --- | --- | --- |
| [argos-pi/](argos-pi/) | The sensor stream, its inspection CLI and watchdog | C | `ARCHITECTURE.md`, then `src/sensor_stream.c` |
| [gps-api/](gps-api/) | Small API on each Pi for team sharing | Python | `argos_gps/server.py` |
| [mac-server/nats/](mac-server/nats/) | Broker and ingest containers, stream setup | Compose, Python | `compose.yaml` |
| [mac-server/ingest/](mac-server/ingest/) | GPS consumers and the map matcher | Python | `argos_ingest/service.py` |
| [mac-server/postgres/](mac-server/postgres/) | Database container and schema | SQL | `sql/schema.sql` |
| [mac-server/api/](mac-server/api/) | Central API for the phones | Python (Flask) | `argos_api/app.py` |
| [mac-server/qwen-tts/](mac-server/qwen-tts/) | On-demand ride narration using the 16-second reference voice | Python (MLX) | `README.md` |
| [argos-osrm/](argos-osrm/) | Bicycle routing engine for South Korea | Compose, Lua | `README.md` |
| [argos-ios/](argos-ios/) | The iPhone app | Swift | `Sources/MainTabView.swift` |
| [argos-stm32/](argos-stm32/) | Room display firmware | C | `Core/Src/main.c` |
| [mac-server/reverse-geocoding/](mac-server/reverse-geocoding/) | Mac service that feeds the STM32 display | Python | `argos_reverse/__main__.py` |
| [mac-server/light/](mac-server/light/) | Switches a bulb on while a rider is riding | Python | `argos_light.py` |

Tools for checking and testing without hardware:

| Tool | Use it to |
| --- | --- |
| [mac-server/argosctl/](mac-server/argosctl/) | Inspect a Pi read-only: `argosctl --host pi0805 status --json` |
| [mac-server/sim-stack/](mac-server/sim-stack/) | Run the whole Mac pipeline in isolation, fed by the real Pi program on synthetic sensors |
| [mac-server/argos-sensor-sim/](mac-server/argos-sensor-sim/) | Simulate a Pi for the phone: synthetic readings on the Ilsan route, the Pi's HTTP and UDP feeds, and the iOS simulation tests |

`argos-ios`, `argos-osrm`, `argos-pi` and `argos-stm32` are separate Git
repositories. Everything else is tracked by the repository at this root.

## Running and checking

[mac-server/README.md](mac-server/README.md) lists every Mac service with its
start, stop and status command. Device wiring and Pi services are in
[RASPI.md](RASPI.md) and [GPIO.md](GPIO.md); the STM32 display is in
[STM32.md](STM32.md).

## A path for studying the system

Follow one GPS reading from the antenna to the phone's History tab:

1. `argos-pi/src/gpsd_reader.c` reads the fix; `sensor_stream.c` queues it and
   publishes it.
2. `mac-server/ingest/argos_ingest/consumer.py` receives it and `store.py`
   inserts it.
3. `mac-server/ingest/argos_ingest/matcher.py` snaps it to the road.
4. `mac-server/postgres/sql/schema.sql` shows the tables and the trigger that
   links a point to the ride it belongs to.
5. `mac-server/api/argos_api/history.py` reads the ride back.
6. `argos-ios/Sources/RideHistory.swift` draws it.

## History

One-time deployment notes, validation runs and earlier reviews are kept in
[mac-server/records/](mac-server/records/) (older notes in [records/history/](mac-server/records/history/)).
Nothing there is run. Recovery backups are in
[mac-server/backups/](mac-server/backups/).
