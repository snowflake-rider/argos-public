import argparse
import ipaddress
import json
import os
import sys
import threading
import urllib.error
import urllib.request

from .route import Route
from .sensors import PHASES, readings
from .server import DEFAULT_TOKEN, Simulator


def phone_target(text):
    """Like ARGOS_PHONE_UDP on the Pi: the datagrams are plaintext, so loopback or Tailscale only."""
    host, _, port = text.rpartition(":")
    address = ipaddress.IPv4Address(host)
    if not (address.is_loopback or address in ipaddress.ip_network("100.64.0.0/10")) or not 0 < int(port) < 65536:
        raise ValueError("Use 127.0.0.1 or a Tailscale IPv4 address with a port")
    return host, int(port)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Synthetic Argos Pi + iPhone sensor feeds. No hardware or production DB writes.")
    parser.add_argument("--url", default="http://127.0.0.1:18766", help="Running simulator URL for control commands")
    parser.add_argument("--token", default=os.environ.get("ARGOS_SIM_TOKEN", DEFAULT_TOKEN), help="Simulation-only bearer token")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Run the local HTTP sensor simulator")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=18766)
    serve.add_argument("--speed-kmh", type=float, default=18)
    serve.add_argument("--phase", choices=[*PHASES, "cycle"], default="healthy")
    serve.add_argument("--loop", action="store_true", help="Repeat the open bike route out and back")
    serve.add_argument("--phone-udp", type=phone_target, default="127.0.0.1:8770", metavar="IPV4:PORT",
                       help="Where the Pi feed datagrams go: the iOS Simulator (default) or an iPhone's Tailscale address")
    commands.add_parser("status", help="Show route, active phase and authenticated request counts")
    commands.add_parser("restart", help="Return simulated riders to the start with fresh timestamps; finish any active recording first")
    phase = commands.add_parser("phase", help="Change a running simulator's sensor state")
    phase.add_argument("name", choices=[*PHASES, "cycle"])
    export = commands.add_parser("sample", help="Print deterministic API payloads without starting a server")
    export.add_argument("--at", type=float, default=0, help="Seconds along the route")
    export.add_argument("--epoch", type=float, default=1_700_000_000, help="Start Unix timestamp; fixed by default for tests")
    export.add_argument("--phase", choices=[*PHASES, "cycle"], default="healthy")
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            with Simulator((args.host, args.port), args.token, args.speed_kmh, args.phase, args.loop) as server:
                print(json.dumps({"synthetic": True, "listen": server.server_address, "phone_udp": args.phone_udp,
                                  "distance_m": server.route.length, "phase": args.phase}), flush=True)
                threading.Thread(target=server.push, args=(args.phone_udp, threading.Event()), daemon=True).start()
                server.serve_forever()
        elif args.command == "sample":
            print(json.dumps(readings(Route(), args.at, args.epoch, phase=args.phase), indent=2, allow_nan=False))
        else:
            path = {"status": "/sim/status", "phase": "/sim/control", "restart": "/sim/restart"}[args.command]
            body = None if args.command == "status" else json.dumps({"phase": args.name} if args.command == "phase" else {}).encode()
            request = urllib.request.Request(args.url.rstrip("/") + path, data=body,
                headers={"Authorization": "Bearer " + args.token, "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5) as response:
                print(json.dumps(json.load(response), ensure_ascii=False, indent=2))
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, urllib.error.URLError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0
