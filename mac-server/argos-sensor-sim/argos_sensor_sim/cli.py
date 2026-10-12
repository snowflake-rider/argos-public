"""CLI contract: JSON results, NDJSON streams, JSON errors on stderr."""
import argparse
import asyncio
import ipaddress
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import uuid

from . import VERSION
from .model import Config, SCENARIOS, SENSORS, Simulation, finite
from .publisher import PublishError, publish
from .server import DEFAULT_TOKEN, SimulatorServer, validate_token


def emit(value, stream=None):
    print(json.dumps(value, allow_nan=False, separators=(",", ":")), file=stream or sys.stdout, flush=True)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def schema():
    return json.loads(Path(__file__).with_name("schema.json").read_text())


def sensor_names(text):
    values = text.split(",")
    if any(value not in SENSORS for value in values) or len(set(values)) != len(values):
        raise argparse.ArgumentTypeError("Use unique comma-separated names: " + ",".join(SENSORS))
    return values


def phone_target(text):
    # Like ARGOS_PHONE_UDP on the Pi: the datagrams are plaintext, so loopback or Tailscale only.
    host, _, port = text.rpartition(":")
    try:
        address = ipaddress.IPv4Address(host)
        if not (address.is_loopback or address in ipaddress.ip_network("100.64.0.0/10")) or not 0 < int(port) < 65536:
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError("Use 127.0.0.1 or a Tailscale IPv4 address with a port, e.g. 127.0.0.1:8770")
    return host, int(port)


def parser():
    root = Parser(prog="argos-sensor-sim", description="Synthetic Pi sensor streams for CLI, NATS and iOS HTTP consumers. No arguments runs all sensors for 10 seconds.")
    root.add_argument("--version", action="version", version=json.dumps({"name": "argos-sensor-sim", "version": VERSION}))
    root.add_argument("--json", action="store_true", help="JSON is already the default")
    commands = root.add_subparsers(dest="command", required=True)
    for name, help_text in (("schema", "Describe commands, readings, units and transport contracts"),
                            ("sensors", "List all simulated sensors and their frequencies"),
                            ("scenarios", "List normal and failure scenarios"),
                            ("sample", "Return a deterministic snapshot, without waiting"),
                            ("run", "Stream newline-delimited JSON sensor readings"),
                            ("publish", "Publish JSON readings to simulator NATS subjects"),
                            ("serve", "Serve authenticated Pi-compatible HTTP endpoints"),
                            ("status", "Inspect a running HTTP simulator"),
                            ("scenario", "Set a running HTTP simulator's scenario")):
        command = commands.add_parser(name, help=help_text, description=help_text)
        command.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
        if name in ("sample", "run", "publish", "serve"):
            command.add_argument("--seed", type=int, default=1)
            command.add_argument("--epoch-ms", type=int, help="Fixed start time; sample defaults to 1700000000000, other modes to now")
            command.add_argument("--run-id", help="Stable replay ID; defaults to sample or a fresh UUID")
            command.add_argument("--speed-kmh", type=float, default=18, help="Baseline speed, 0..60; varies gently by 10%%")
            command.add_argument("--rider-id", type=int, choices=(1, 2), default=1)
            command.add_argument("--scenario", choices=list(SCENARIOS), default="healthy")
            command.add_argument("--namespace", default="sim.argos", help="NATS subjects, must start with sim.")
        if name in ("sample", "run", "publish"):
            command.add_argument("--sensors", type=sensor_names, default=list(SENSORS), help="Comma-separated sensor names (default: all five)")
        if name == "sample":
            command.add_argument("--at", type=float, default=0, help="Elapsed seconds")
            command.add_argument("--api", action="store_true", help="Show HTTP endpoint payloads instead of sensor payloads")
        if name in ("run", "publish"):
            command.add_argument("--duration", type=float, default=10, help="Seconds to emit, exclusive endpoint; 0 runs until stopped")
            command.add_argument("--fast", action="store_true", help="Emit a finite timeline without sleeping")
        if name == "publish":
            command.add_argument("--nats-url", required=True, help="Explicit nats:// or tls:// simulator broker, no embedded credentials")
            command.add_argument("--jetstream", action="store_true", help="Require PubAck from an existing stream; never creates or edits streams")
        if name == "serve":
            command.add_argument("--host", default="127.0.0.1")
            command.add_argument("--port", type=int, default=28766, help="HTTP port (0 chooses a free port)")
            command.add_argument("--phone-udp", type=phone_target, metavar="IPV4:PORT",
                                 help="Also send the Pi's phone feed as UDP datagrams, e.g. 127.0.0.1:8770 for the iOS Simulator")
        if name in ("status", "scenario"):
            command.add_argument("--url", default="http://127.0.0.1:28766")
        if name == "scenario":
            command.add_argument("name", choices=list(SCENARIOS))
    return root


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def control(url, scenario=None):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError("Use an http:// or https:// host:port URL without credentials or a path")
    _ = parts.port
    token = validate_token(os.environ.get("ARGOS_SIM_TOKEN", DEFAULT_TOKEN))
    path = "/sim/status" if scenario is None else "/sim/control"
    body = None if scenario is None else json.dumps({"scenario": scenario}).encode()
    request = urllib.request.Request(url.rstrip("/") + path, data=body,
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    # No redirects or ambient proxy: keep the simulator token on the selected host.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=5) as response:
        raw = response.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("Simulator response exceeded 1 MiB")
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get("synthetic") is not True or result.get("ok") is not True:
            raise ValueError("Unexpected simulator response")
        return result


def run(args):
    if args.command == "schema":
        emit(schema())
        return
    if args.command == "sensors":
        emit({"schema_version": 1, "synthetic": True, "sensors": SENSORS})
        return
    if args.command == "scenarios":
        emit({"schema_version": 1, "scenarios": SCENARIOS})
        return
    if args.command in ("status", "scenario"):
        emit(control(args.url, args.name if args.command == "scenario" else None))
        return
    epoch_ms = args.epoch_ms if args.epoch_ms is not None else (1_700_000_000_000 if args.command == "sample" else time.time_ns() // 1_000_000)
    config = Config(seed=args.seed, epoch_ms=epoch_ms, speed_kmh=args.speed_kmh, rider_id=args.rider_id,
                    run_id=args.run_id or ("sample" if args.command == "sample" else uuid.uuid4().hex), namespace=args.namespace)
    simulation = Simulation(config)
    if args.command == "sample":
        finite(args.at, 0, 86400, "at seconds")
        if args.api and args.sensors != list(SENSORS):
            raise ValueError("--sensors cannot filter --api; API projections share all sensors")
        emit(simulation.api(args.at, args.scenario) if args.api else simulation.snapshot(args.at, args.scenario, args.sensors))
    elif args.command == "serve":
        if not 0 <= args.port <= 65535:
            raise ValueError("port must be 0..65535")
        with SimulatorServer((args.host, args.port), simulation, args.scenario, os.environ.get("ARGOS_SIM_TOKEN", DEFAULT_TOKEN)) as server:
            emit({"schema_version": 1, "type": "server.ready", "synthetic": True, "ok": True,
                  "host": server.server_address[0], "port": server.server_address[1],
                  "run_id": config.run_id, "scenario": args.scenario, "token_environment": "ARGOS_SIM_TOKEN",
                  "phone_udp": args.phone_udp and "%s:%d" % args.phone_udp})
            if args.phone_udp:
                threading.Thread(target=server.push, args=(args.phone_udp, threading.Event()), daemon=True).start()
            server.serve_forever(poll_interval=.2)
    else:
        finite(args.duration, 0, 86400, "duration seconds")
        if args.fast and args.duration == 0:
            raise ValueError("--fast requires a finite, positive --duration")
        if args.command == "publish":
            asyncio.run(publish(simulation, args.scenario, args.sensors, args.duration,
                                not args.fast, args.nats_url, args.jetstream, emit))
        else:
            start = time.monotonic()
            for event in simulation.events(args.duration, args.sensors, args.scenario):
                if not args.fast:
                    time.sleep(max(0, start + event["elapsed_ms"] / 1000 - time.monotonic()))
                emit(event)


def main(argv=None):
    # Foreground processes are the lifecycle API for the future simulator app.
    # Closing stdout or sending SIGINT/SIGTERM exits without leaving a daemon.
    def stop(*_):
        raise KeyboardInterrupt
    old = signal.signal(signal.SIGTERM, stop)
    try:
        arguments = list(sys.argv[1:] if argv is None else argv)
        if not arguments or arguments == ["--json"]:
            arguments.insert(0, "run")
        args = parser().parse_args(arguments)
        run(args)
        return 0
    except (KeyboardInterrupt, BrokenPipeError):
        # Avoid a second BrokenPipeError during interpreter shutdown.
        if sys.stdout is not None:
            try:
                sys.stdout.flush()
            except BrokenPipeError:
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (ValueError, OverflowError) as exc:
        emit({"schema_version": 1, "ok": False, "error": {"code": "invalid_argument", "message": str(exc)}}, sys.stderr)
        return 2
    except (OSError, PublishError, urllib.error.URLError) as exc:
        message = str(exc) if isinstance(exc, PublishError) else f"Transport failed ({type(exc).__name__})"
        emit({"schema_version": 1, "ok": False, "error": {"code": "transport_error", "message": message}}, sys.stderr)
        return 3
    finally:
        signal.signal(signal.SIGTERM, old)
