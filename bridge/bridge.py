"""Authenticated LAN bridge from the Argos read API to the existing STM32 UI."""
import argparse
import asyncio
import contextlib
import hmac
import ipaddress
import json
import logging
import math
from pathlib import Path
import urllib.request


LOG = logging.getLogger("argos.stm32")
USERS = (1, 2)


def display_messages(user_id, payload):
    """Only validated coordinates/status enter the board's line protocol."""
    if not isinstance(payload, dict):
        raise ValueError("invalid API response")
    if type(payload.get("user_id")) is not int or payload["user_id"] != user_id:
        raise ValueError("unexpected user")
    if type(payload.get("has_fix")) is not bool or type(payload.get("stale")) is not bool:
        raise ValueError("missing GPS state")
    point = payload["point"]
    if point is None:
        status, address = "NO DATA", "No GPS data"
    elif not isinstance(point, dict):
        raise ValueError("invalid point")
    elif not payload["has_fix"]:
        status, address = "NO FIX", "No valid GPS fix"
    else:
        latitude, longitude = point["latitude_deg"], point["longitude_deg"]
        for value, bound in ((latitude, 90), (longitude, 180)):
            if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > bound:
                raise ValueError("invalid coordinates")
        status = "STALE" if payload["stale"] else "LIVE"
        address = f"{latitude:.6f}, {longitude:.6f}"
    return messages(user_id, status, address), status


def messages(user_id, status, address):
    return (f"[ARGOS]NAME@{user_id}@User {user_id} ({status})\n"
            f"[ARGOS]ADDR@{user_id}@{address}\n").encode("ascii")


class Bridge:
    def __init__(self, config, api_token):
        self.config = config
        self.api_token = api_token
        self.active = None

    def read_latest(self, user_id):
        request = urllib.request.Request(
            self.config["api_base_url"].rstrip("/") + f"/v1/gps/latest?user_id={user_id}",
            headers={"Authorization": "Bearer " + self.api_token, "Accept": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            body = response.read(16385)
        if len(body) > 16384:
            raise ValueError("oversized API response")
        return json.loads(body)

    async def send_positions(self, writer):
        previous = {}
        while True:
            results = await asyncio.gather(
                *(asyncio.to_thread(self.read_latest, user) for user in USERS),
                return_exceptions=True,
            )
            for user_id, result in zip(USERS, results):
                try:
                    if isinstance(result, Exception):
                        raise result
                    data, status = display_messages(user_id, result)
                except (ValueError, KeyError, TypeError, OSError):
                    data = messages(user_id, "OFFLINE", "Database API unavailable")
                    status = "OFFLINE"
                if previous.get(user_id) != status:
                    LOG.info("User %d: %s", user_id, status)
                    previous[user_id] = status
                writer.write(data)
            await asyncio.wait_for(writer.drain(), timeout=5)
            await asyncio.sleep(self.config["poll_seconds"])

    async def receive_sensor_messages(self, reader):
        # Preserve the device's existing sensor/display loop. This read bridge
        # intentionally does not store its legacy DHT/CDS upload messages.
        announced = False
        while line := await reader.readline():
            if not announced and b"]DHT@" in line:
                LOG.info("STM32 sensor uplink received; GPS bridge is read-only")
                announced = True

    async def client(self, reader, writer):
        peer = writer.get_extra_info("peername")
        tasks = set()
        try:
            if peer[0] != self.config["client_ip"]:
                LOG.warning("Rejected connection from an unconfigured device address")
                return
            login = await asyncio.wait_for(reader.readuntil(b"]"), timeout=5)
            expected = ("[" + self.config["device_id"] + ":" + self.config["device_key"] + "]").encode("ascii")
            if not hmac.compare_digest(login, expected):
                LOG.warning("Rejected invalid device authentication")
                return
            if self.active is not None:
                self.active.close()
            self.active = writer
            LOG.info("STM32 authenticated from %s", peer[0])
            tasks = {asyncio.create_task(self.send_positions(writer)),
                     asyncio.create_task(self.receive_sensor_messages(reader))}
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            LOG.info("STM32 connection ended")
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if self.active is writer:
                self.active = None
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()


async def serve(config_path):
    config = json.loads(config_path.read_text())
    bind = ipaddress.ip_address(config["bind"])
    if not bind.is_private or bind.is_unspecified:
        raise ValueError("bridge must bind to a specific private LAN address")
    ipaddress.ip_address(config["client_ip"])
    if not 1 <= config["poll_seconds"] <= 60:
        raise ValueError("poll_seconds must be between 1 and 60")
    if len(config["device_key"]) < 32:
        raise ValueError("device key is too short")
    if config["api_base_url"] != "http://127.0.0.1:8767":
        raise ValueError("this LAN bridge reads only the local Argos API")
    settings = dict(line.split("=", 1) for line in Path(config["api_env_file"]).read_text().splitlines()
                    if line and not line.startswith("#"))
    bridge = Bridge(config, settings["ARGOS_API_TOKEN"])
    server = await asyncio.start_server(bridge.client, config["bind"], config["port"], limit=512)
    LOG.info("Listening on %s:%d; reading GPS for users 1 and 2", config["bind"], config["port"])
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home() / ".config/argos/stm32/bridge.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(serve(args.config))
    except KeyboardInterrupt:
        pass
