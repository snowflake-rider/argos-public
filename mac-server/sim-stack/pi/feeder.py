#!/usr/bin/env python3
"""Synthetic sensor inputs for the unmodified argos-sensor-stream binary.

Stands in for the hardware of a Pi: GPSD (TCP JSON), the UWB module and the
REYAX LoRa module (each on a pseudo-terminal), and the rear-radar BLE bridge
(a fake BlueZ on a private D-Bus). The stream binary is started as a child and
reads them exactly as it does on a Pi.
"""
import json
import math
import os
import pty
import random
import secrets
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import tty
from datetime import datetime, timezone
from pathlib import Path

RIDER = int(os.environ.get("ARGOS_RIDER_ID", "1"))
DEVICE = os.environ["GPSD_DEVICE"]
GPSD_PORT = int(os.environ.get("GPSD_PORT", "2947"))
UWB_LINK = Path(os.environ["UWB_DEVICE"])
LORA_LINK = Path(os.environ["LORA_PORT"])
LORA_KEY = Path(os.environ["LORA_KEY_FILE"])
RADAR_ADDRESS = os.environ["RADAR_ADDRESS"].upper()
BUS_ADDRESS = os.environ["DBUS_SYSTEM_BUS_ADDRESS"]
NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
SCENARIO_FILE = Path(os.environ.get("SIM_SCENARIO_FILE", "/run/sim/scenario"))
SPEED_KMH = float(os.environ.get("SIM_SPEED_KMH", "18"))
SCENARIOS = ("healthy", "approach", "gps-loss", "uwb-loss", "radar-stale", "lora-loss")
EARTH = 6_371_008.8
started = time.monotonic()
stopping = threading.Event()


def scenario():
    try:
        name = SCENARIO_FILE.read_text().strip()
    except OSError:
        return "healthy"
    return name if name in SCENARIOS else "healthy"


def now_ms():
    return int(time.time() * 1000)


def meters(a, b):
    """Local flat distance between two [lon, lat] points; the route spans a few km."""
    north = math.radians(b[1] - a[1]) * EARTH
    east = math.radians(b[0] - a[0]) * EARTH * math.cos(math.radians(a[1]))
    return math.hypot(north, east), math.degrees(math.atan2(east, north)) % 360


class Route:
    def __init__(self, path):
        self.points = json.loads(Path(path).read_text())["coordinates"]
        self.legs, self.marks = [], [0.0]
        for a, b in zip(self.points, self.points[1:]):
            length, course = meters(a, b)
            if length > 0:
                self.legs.append((a, b, length, course))
                self.marks.append(self.marks[-1] + length)
        self.length = self.marks[-1]

    def at(self, travelled):
        """Position and course after `travelled` meters; the closed route repeats."""
        travelled %= self.length
        low, high = 0, len(self.legs) - 1
        while low < high:
            middle = (low + high) // 2
            if self.marks[middle + 1] < travelled:
                low = middle + 1
            else:
                high = middle
        a, b, length, course = self.legs[low]
        part = (travelled - self.marks[low]) / length
        return a[1] + (b[1] - a[1]) * part, a[0] + (b[0] - a[0]) * part, course


route = Route(Path(__file__).with_name("route.json"))


def rider_state(rider, elapsed):
    """Rider 2 rides about 32 m ahead of rider 1 on the same route."""
    speed = SPEED_KMH / 3.6
    travelled = speed * (elapsed + 1.2 * (1 - math.cos(elapsed / 12))) + (32 if rider == 2 else 0)
    lat, lon, course = route.at(travelled)
    return lat, lon, course, speed * (1 + 0.1 * math.sin(elapsed / 12))


def gpsd():
    """One GPSD client at a time: VERSION, wait for ?WATCH, then TPV and SKY at 1 Hz."""
    listener = socket.create_server(("127.0.0.1", GPSD_PORT))
    listener.settimeout(1)
    noise, north, east = random.Random(RIDER), 0.0, 0.0
    while not stopping.is_set():
        try:
            client, _ = listener.accept()
        except socket.timeout:
            continue
        try:
            client.sendall(b'{"class":"VERSION","release":"3.25","rev":"3.25","proto_major":3,"proto_minor":15}\n')
            client.settimeout(10)
            watch = b""
            while b"?WATCH" not in watch:
                chunk = client.recv(4096)
                if not chunk:
                    raise ConnectionError
                watch += chunk
            tick = math.floor(time.monotonic() - started) + 1
            while not stopping.is_set():
                stopping.wait(max(0, started + tick - time.monotonic()))
                stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                lat, lon, course, speed = rider_state(RIDER, tick)
                if scenario() == "gps-loss":
                    reports = [{"class": "TPV", "device": DEVICE, "mode": 1, "time": stamp},
                               {"class": "SKY", "device": DEVICE, "nSat": 4,
                                "satellites": [{"PRN": n, "used": False} for n in range(1, 5)]}]
                else:
                    # Receiver error drifts slowly (about 1.5 m), as it does on a real fix.
                    north, east = .95 * north + noise.gauss(0, .5), .95 * east + noise.gauss(0, .5)
                    lat += math.degrees(north / EARTH)
                    lon += math.degrees(east / (EARTH * math.cos(math.radians(lat))))
                    used = 11 + tick % 3
                    reports = [{"class": "TPV", "device": DEVICE, "mode": 3, "status": 1, "time": stamp,
                                "lat": round(lat, 7), "lon": round(lon, 7), "altMSL": round(18 + .8 * math.sin(tick / 60), 2),
                                "speed": round(speed, 3), "track": round(course, 2)},
                               {"class": "SKY", "device": DEVICE, "hdop": round(.7 + .15 * noise.random(), 2),
                                "nSat": used + 4,
                                "satellites": [{"PRN": n, "used": n <= used} for n in range(1, used + 5)]}]
                client.sendall("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in reports).encode())
                tick += 1
        except OSError:
            pass
        finally:
            client.close()


def send(port, text):
    try:
        os.write(port, text.encode())
    except OSError:
        pass


def uwb(master):
    """The UWB module: answers the start check, then ranges to the other rider at 2 Hz."""
    wire = "02AA" if RIDER == 1 else "01AA"
    noise = random.Random(RIDER + 10)
    seen, ranging, due = b"", True, time.monotonic()
    while not stopping.is_set():
        if select.select([master], [], [], max(0, due - time.monotonic()))[0]:
            # Commands carry no CR/LF: "+++" enters AT mode, "AT+EXIT" resumes ranging.
            try:
                seen = (seen + os.read(master, 256))[-16:]
            except OSError:
                stopping.wait(0.05)
            if b"+++" in seen:
                seen, ranging = b"", False
                send(master, "AT_MODE\r\n")
            elif b"AT+EXIT" in seen:
                seen, ranging = b"", True
                send(master, "OK\r\n")
            continue
        due += 0.5
        if not ranging or scenario() == "uwb-loss":
            continue
        elapsed = time.monotonic() - started
        mine, peer = rider_state(RIDER, elapsed), rider_state(3 - RIDER, elapsed)
        distance = meters((mine[1], mine[0]), (peer[1], peer[0]))[0] + noise.gauss(0, .15)
        send(master, f"P0,{wire},{max(0, distance) * 100:.2f}cm,{22 + noise.uniform(-1, 1):.2f}dB\r\n")


def lora(master):
    """The REYAX module with its paired settings, and the other rider on the air behind it:
    each position the stream sends is acknowledged, and the peer's position arrives every 5 s."""
    peer, noise = 3 - RIDER, random.Random(RIDER + 20)
    settings = {"ADDRESS": str(200 + RIDER), "NETWORKID": "6", "BAND": "920900000", "PARAMETER": "9,7,1,4", "MODE": "0"}
    session, sequence, pending, due = secrets.token_hex(8), 0, b"", time.monotonic() + 2.5

    def receive(payload):
        send(master, f"+RCV={200 + peer},{len(payload)},{payload},{round(-71 + 2 * noise.uniform(-1, 1))},9\r\n")

    while not stopping.is_set():
        if select.select([master], [], [], max(0, due - time.monotonic()))[0]:
            try:
                pending += os.read(master, 1024)
            except OSError:
                stopping.wait(0.05)
            *lines, pending = pending.split(b"\n")
            for line in lines:
                command = line.strip().decode("ascii", "replace")
                if command.startswith("AT+SEND="):
                    # AT+SEND=<address>,<length>,AG1,<kind>,<rider>,<session>,<sequence>,...
                    send(master, "+OK\r\n")
                    fields = command.split(",")
                    if fields[3:4] == ["G"] and len(fields) > 6 and scenario() != "lora-loss":
                        receive(f"AG1,A,{peer},{fields[5]},{fields[6]},{now_ms()}")
                elif command == "AT" or command.startswith("AT+CPIN="):
                    send(master, "+OK\r\n")
                elif command.endswith("?") and command[3:-1] in settings:
                    send(master, f"+{command[3:-1]}={settings[command[3:-1]]}\r\n")
                else:
                    send(master, "+ERR=4\r\n")
            continue
        due += 5
        if scenario() == "lora-loss":
            continue
        sequence, now = sequence + 1, now_ms()
        lat, lon, _, _ = rider_state(peer, time.monotonic() - started)
        receive(f"AG1,G,{peer},{session},{sequence},{now},{now - 400},{lat:.6f},{lon:.6f}")


def radar_frame(sequence):
    """One line from the radar bridge (T,sequence,count,alarm, then five numbers per target),
    or None while the radar is silent."""
    elapsed, phase = time.monotonic() - started, scenario()
    if phase == "radar-stale":
        return None
    distance, direction, speed = round(65 + 8 * math.sin(elapsed / 8)), int(math.cos(elapsed / 8) < 0), round(abs(math.cos(elapsed / 8)) * 3.6)
    if phase == "approach":
        # A vehicle closes from 90 m at 14 km/h, passes, then pulls away; repeats every 40 s.
        lap = elapsed % 40
        distance, direction, speed = round(90 - lap * 14 / 3.6), 1, 14
        if lap >= 30:
            distance, direction, speed = round(10 + (lap - 30) * 3), 0, 11
    if distance <= 0:
        return f"T,{sequence},0,0\n".encode()
    alarm = int(direction == 1 and speed > 0 and (distance <= 10 or distance * 3.6 / speed <= 2))
    return f"T,{sequence},1,{alarm},-8,{distance},{direction},{speed},18\n".encode()


def bluez(ready):
    """BlueZ as radar_receiver.c sees it: a powered adapter and the connected radar bridge with
    its Nordic UART notify characteristic, which delivers a frame five times a second."""
    from gi.repository import Gio, GLib
    while True:
        try:
            bus = Gio.DBusConnection.new_for_address_sync(
                BUS_ADDRESS, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
            break
        except GLib.Error:
            time.sleep(0.1)
    device = "/org/bluez/hci0/dev_" + RADAR_ADDRESS.replace(":", "_")
    service, tx = device + "/service0001", device + "/service0001/char0002"
    text, flag, path = (lambda v: GLib.Variant("s", v)), (lambda v: GLib.Variant("b", v)), (lambda v: GLib.Variant("o", v))
    objects = {
        "/org/bluez/hci0": {"org.bluez.Adapter1": {"Powered": flag(True)}},
        device: {"org.bluez.Device1": {"Address": text(RADAR_ADDRESS), "Connected": flag(True), "ServicesResolved": flag(True)}},
        service: {"org.bluez.GattService1": {"UUID": text(NUS_SERVICE), "Device": path(device)}},
        tx: {"org.bluez.GattCharacteristic1": {"UUID": text(NUS_TX), "Service": path(service)}},
    }
    node = Gio.DBusNodeInfo.new_for_xml(
        "<node><interface name='org.freedesktop.DBus.ObjectManager'><method name='GetManagedObjects'>"
        "<arg type='a{oa{sa{sv}}}' direction='out'/></method></interface>"
        "<interface name='org.bluez.GattCharacteristic1'><method name='StartNotify'/><method name='StopNotify'/>"
        "</interface></node>")

    def called(_bus, _sender, _path, _interface, method, _parameters, invocation):
        invocation.return_value(GLib.Variant("(a{oa{sa{sv}}})", (objects,)) if method == "GetManagedObjects" else None)

    sequence = 0

    def notify():
        nonlocal sequence
        sequence += 1
        frame = radar_frame(sequence)
        if frame:
            bus.emit_signal(None, tx, "org.freedesktop.DBus.Properties", "PropertiesChanged", GLib.Variant(
                "(sa{sv}as)", ("org.bluez.GattCharacteristic1", {"Value": GLib.Variant("ay", frame)}, [])))
        return True

    bus.register_object("/", node.interfaces[0], called, None, None)
    bus.register_object(tx, node.interfaces[1], called, None, None)
    bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                  GLib.Variant("(su)", ("org.bluez", 0)), None, Gio.DBusCallFlags.NONE, -1, None)
    GLib.timeout_add(200, notify)
    ready.set()
    GLib.MainLoop().run()


def serial_port(link):
    """A pseudo-terminal behind `link`. The slave end stays open here so the module never appears unplugged."""
    master, slave = pty.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    link.parent.mkdir(parents=True, exist_ok=True)
    link.unlink(missing_ok=True)
    link.symlink_to(os.ttyname(slave))
    return master


def main():
    SCENARIO_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not SCENARIO_FILE.exists():
        SCENARIO_FILE.write_text(os.environ.get("SIM_SCENARIO", "healthy") + "\n")
    Path(os.environ["ARGOS_STREAM_STATUS"]).parent.mkdir(parents=True, exist_ok=True)
    LORA_KEY.write_text(secrets.token_hex(16).upper())
    bus = subprocess.Popen(["dbus-daemon", f"--config-file={Path(__file__).with_name('bus.conf')}", "--nofork", "--nopidfile"])
    radar = threading.Event()
    for target, args in ((gpsd, ()), (uwb, (serial_port(UWB_LINK),)), (lora, (serial_port(LORA_LINK),)), (bluez, (radar,))):
        threading.Thread(target=target, args=args, daemon=True).start()
    radar.wait(10)
    stream = subprocess.Popen(sys.argv[1:])
    signal.signal(signal.SIGTERM, lambda *_: stream.terminate())
    signal.signal(signal.SIGINT, lambda *_: stream.terminate())
    code = stream.wait()
    stopping.set()
    bus.terminate()
    raise SystemExit(code)


if __name__ == "__main__":
    main()
