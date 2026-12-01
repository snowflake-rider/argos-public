# Simulated Argos stack

[한국어](README.md) · **English**

A second, isolated copy of the Mac pipeline, fed by a simulated rider 1 Pi. Use
it to test ingestion, map matching, the API and the iOS app without hardware and
without writing synthetic rides into the live `argos` database.

```text
pi0805 container: synthetic sensors → argos-sensor-stream (unmodified C binary)
    → GPS → sim broker → argos-ingest → sim PostgreSQL ↔ live OSRM (read-only)
    → UWB, radar, LoRa → phone UDP feed only     ↑
                                        sim API on 127.0.0.1:28767
```

Everything except the sensor inputs is the real thing: the Pi binary is built
from the `devices/pi/src` working tree, ingest and API are built from `../../server/ingest` and
`../../server/api`, and the database is created from `../../server/postgres/sql/schema.sql`. The
simulated Pi publishes as rider 1 with hostname `pi0805`, so the Mac side cannot
tell it from the real one.

As on the Pis, only GPS reaches the Mac side. UWB, radar and LoRa readings exist
in the stream's status snapshot and in the phone feed; they add no rows to
`app.telemetry`. A simulation database created before 2026-10-12 still holds
older rows of those kinds.

## Use

```sh
./simctl start      # create credentials, build, start, copy riders, create streams
./simctl status     # containers, scenario, GPS row counts, the Pi's UWB/LoRa/radar/phone feed state
./simctl scenario approach
./simctl stop
```

`start` is safe to repeat. Scenarios: `healthy`, `approach` (a vehicle closes
from behind through CAUTION/WARNING/DANGER every 40 s), `gps-loss`, `uwb-loss`,
`radar-stale`. A scenario lasts until changed or the Pi container
restarts.

| Service | Mac address | Live counterpart |
| --- | --- | --- |
| Broker | `127.0.0.1:24222` | `4222` |
| PostgreSQL | `127.0.0.1:25432` | `5432` |
| API | `127.0.0.1:28767` | `8767` |

Credentials are generated once under `~/.config/argos/sim/` and are separate
from the live ones. `start` copies only `app.users` from the live database, so
the same Google accounts sign in and map to the same rider and Pi; no ride data
is copied. To discard all simulated data: `docker compose down -v` here.

## What is synthetic

`pi/feeder.py` replaces the hardware of a Pi and nothing else. UWB and LoRa
are optional to the binary: it configures the fake radio as it would a real one
and only reads the fake UWB module.

| Input | On a Pi | Here |
| --- | --- | --- |
| GPS | GPSD on TCP 2947 | Fake GPSD: TPV and SKY at 1 Hz along `pi/route.json` |
| UWB | Serial module (`UWB_DEVICE`) | Pseudo-terminal: range lines at 2 Hz to a virtual rider 2 about 32 m ahead |
| LoRa | REYAX serial module (`LORA_PORT`) | Pseudo-terminal: answers the AT configuration commands and accepts each position sent. The link is one-way (rider 1 sends, rider 2 listens), so the simulated rider 1 receives nothing |
| Rear radar | ESP32-C3 bridge over BlueZ (`RADAR_ADDRESS`) | A private D-Bus (`pi/bus.conf`, `DBUS_SYSTEM_BUS_ADDRESS`) with a fake `org.bluez`: one connected device whose Nordic UART characteristic notifies a radar frame at 5 Hz |

`radar_receiver.c` has no test or loopback input, so the radar is fed through
the same BlueZ D-Bus interface it uses on a Pi. The container has no Bluetooth
and no access to the Mac's.

The route is a 6.8 km closed bicycle route around Ilsan Lake Park from the Mac
OSRM engine, ridden at 18 km/h (`SIM_SPEED_KMH`) with about 1.5 m of slowly
drifting position error. Readings are not marked synthetic, because the
unmodified binary labels them as it does on a Pi; isolation comes from the
separate broker and database.

## Testing clients

- **iOS:** build with `ARGOS_SESSION_API_URL` pointing at the simulated API.
  The iOS Simulator reaches `http://127.0.0.1:28767`; for a phone, start with
  `ARGOS_SIM_API_BIND_IP=<Mac Tailscale IPv4> ./simctl start` and use that address.
- **Phone sensor feed:** `ARGOS_SIM_PHONE_UDP=<phone Tailscale IPv4>:8770 ./simctl start`
  makes the simulated Pi push GPS, UWB, radar and LoRa readings to the phone, as
  pi0805 does. The binary accepts only a Tailscale address (`100.64.0.0/10`) or
  loopback; with `127.0.0.1:8770` the datagrams stay inside the Pi container,
  where a UDP listener run with `docker exec` can read them.
- **Not simulated:** the Pi phone API on port 8766 (`gps-api`), rider 2's Pi,
  camera and vision, and the STM32 feed, which reads the live API on port 8767.
