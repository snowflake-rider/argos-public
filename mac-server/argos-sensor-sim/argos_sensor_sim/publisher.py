"""Optional NATS adapter. Only simulator subjects are accepted by Config."""
import asyncio
import json
import os
from urllib.parse import urlsplit


class PublishError(Exception):
    pass


async def publish(simulation, scenario, sensors, duration, realtime, url, jetstream, emit):
    parts = urlsplit(url)
    if parts.scheme not in ("nats", "tls") or not parts.hostname or parts.username or parts.password or parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError("Use a nats:// or tls:// host:port URL; put credentials in ARGOS_SIM_NATS_TOKEN")
    _ = parts.port  # Validate a malformed/out-of-range port before connecting.
    try:
        import nats
    except ImportError as exc:
        raise PublishError("Install the optional requirements.txt in this CLI's .venv to use publish") from exc
    failures = []

    async def on_error(error):
        failures.append(type(error).__name__)

    connection = None
    try:
        connection = await nats.connect(servers=[url], name="argos-sensor-sim", allow_reconnect=False,
                                        connect_timeout=3, max_reconnect_attempts=0,
                                        token=os.environ.get("ARGOS_SIM_NATS_TOKEN"), error_cb=on_error)
        stream = connection.jetstream(timeout=3) if jetstream else None
        start, count = asyncio.get_running_loop().time(), 0
        for event in simulation.events(duration, sensors, scenario):
            if realtime:
                await asyncio.sleep(max(0, start + event["elapsed_ms"] / 1000 - asyncio.get_running_loop().time()))
            raw = json.dumps(event["data"], allow_nan=False, separators=(",", ":")).encode()
            identifier = f"{event['run_id']}:{event['rider_id']}:{event['sensor']}:{event['sequence']}"
            headers = {"Nats-Msg-Id": identifier, "Argos-Synthetic": "true"}
            if stream:
                ack = await stream.publish(event["subject"], raw, headers=headers, timeout=3)
                delivery = {"mode": "jetstream", "stream": ack.stream, "stream_sequence": ack.seq,
                            "duplicate": ack.duplicate}
            else:
                await connection.publish(event["subject"], raw, headers=headers)
                await connection.flush(timeout=3)
                delivery = {"mode": "core_nats", "flushed": True, "persisted": None}
            if failures:
                raise PublishError("NATS rejected or interrupted publishing; inspect broker permissions and availability")
            count += 1
            emit({"schema_version": 1, "type": "publish.ack", "synthetic": True, "ok": True,
                  "subject": event["subject"], "sensor": event["sensor"], "sequence": event["sequence"],
                  "run_id": event["run_id"], "delivery": delivery})
        return count
    except (PublishError, BrokenPipeError):
        raise
    except Exception as exc:
        # NATS exceptions can include a URL or credentials. Report type only.
        raise PublishError(f"NATS publish failed ({type(exc).__name__}); no delivery is claimed for the failed message") from exc
    finally:
        if connection:
            await connection.close()
