"""Container entry point: `python -m argos_ingest.service`.

One process runs four workers:
- a GPS consumer for each rider (consumer.py), writing app.gps_points;
- the clip-event consumer (events.py), writing app.telemetry;
- the map matcher (matcher.py), reading raw GPS and writing matched points.

Settings come from the environment (see mac-server/nats/compose.yaml).
"""
import asyncio
import json
import logging
import os
from pathlib import Path
import signal

import nats

from . import db, events, matcher
from .config import RIDERS
from .consumer import subscribe

EVENTS_STREAM = "ARGOS_EVENTS"
EVENTS_DURABLE = "events-postgres"
log = logging.getLogger(__name__)


async def run():
    """Return True after a requested stop, False when a worker ended on its own."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    servers = os.environ["NATS_URL"].split(",")
    credentials = json.loads(Path(os.environ["NATS_AUTH_FILE"]).read_text())
    # GPS and clip events are written as the database owner; the matcher has
    # its own restricted login (db.MATCHER_DSN).
    dsn = db.writer_dsn()
    # Schema changes belong to explicit migrations, never consumer startup:
    # fail here if app.telemetry lacks a column the events consumer writes.
    with db.connect(dsn) as conn:
        conn.execute("SELECT " + ",".join(events.COLUMNS) + " FROM app.telemetry LIMIT 0")
    workers, nc, tasks = [], None, []
    try:
        # Each rider keeps its own stream, durable consumer and enforced user ID.
        for rider in RIDERS:
            workers.append(await subscribe(
                dsn, servers, credentials,
                subject=f"argos.rider{rider}.gps.batch",
                stream=f"ARGOS_RIDER{rider}_GPS",
                durable=f"rider{rider}-postgres",
                expected_user_id=rider))
        nc = await nats.connect(servers, **credentials,
                                name="argos-mac-ingest", max_reconnect_attempts=-1)
        tasks.append(asyncio.create_task(events.consume(
            nc.jetstream(), EVENTS_STREAM, EVENTS_DURABLE, stop, dsn)))
        log.info("Ready: stream=%s durable=%s", EVENTS_STREAM, EVENTS_DURABLE)
        tasks.append(asyncio.create_task(matcher.run(stop, db.MATCHER_DSN)))
        waiter = asyncio.create_task(stop.wait())
        tasks.append(waiter)
        done, _ = await asyncio.wait([*tasks, *(worker.task for worker in workers)],
                                     return_when=asyncio.FIRST_COMPLETED)
        # One worker ending takes the process down so Docker restarts all of them.
        return waiter in done
    finally:
        stop.set()
        for worker in workers:
            try:
                await worker.close()
            except Exception:
                log.exception("GPS consumer ended with an error")
        for result in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(result, Exception):
                log.error("Telemetry consumer or map matcher ended with an error: %s",
                          type(result).__name__)
        if nc:
            await nc.drain()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raise SystemExit(0 if asyncio.run(run()) else 1)


if __name__ == "__main__":
    main()
