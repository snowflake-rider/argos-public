"""Run rider GPS and telemetry ingestion plus Mac map matching in one process."""
import asyncio
import json
import logging
import os
from pathlib import Path
import signal

import nats
from psycopg.conninfo import make_conninfo

from . import events, matcher
from .consumer import subscribe

RIDERS = (1, 2)
log = logging.getLogger(__name__)


async def run():
    """Return True after a requested stop, False when a consumer ended on its own."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    dsn = os.environ.get("ARGOS_DATABASE_URL") or make_conninfo(
        dbname="argos", user=os.environ["POSTGRES_USER"],
        password=os.environ.get("POSTGRES_PASSWORD", ""))
    servers = os.environ["NATS_URL"].split(",")
    # Schema changes belong to explicit migrations, never consumer startup.
    with events.connect() as db:
        db.execute('SELECT ' + ','.join(events.COLUMNS) + ' FROM app.telemetry LIMIT 0')
    workers, nc, tasks = [], None, []
    try:
        # Each rider keeps its own stream, durable consumer and enforced user ID.
        for rider in RIDERS:
            workers.append(await subscribe(
                dsn, servers, f"argos.rider{rider}.gps.batch", f"ARGOS_RIDER{rider}_GPS",
                f"rider{rider}-postgres", None, rider))
        nc = await nats.connect(servers, **json.loads(Path(os.environ['NATS_AUTH_FILE']).read_text()),
                                name="argos-mac-ingest", max_reconnect_attempts=-1)
        tasks.append(asyncio.create_task(events.consume(
            nc.jetstream(), 'ARGOS_EVENTS', 'events-postgres', stop)))
        log.info("Ready: stream=ARGOS_EVENTS durable=events-postgres")
        # Map matching writes through its own restricted database role (PG* environment).
        tasks.append(asyncio.create_task(matcher.run(stop)))
        waiter = asyncio.create_task(stop.wait())
        tasks.append(waiter)
        done, _ = await asyncio.wait([*tasks, *(worker.task for worker in workers)],
                                     return_when=asyncio.FIRST_COMPLETED)
        # One consumer ending takes the process down so Docker restarts all of them.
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
                log.error("Telemetry consumer or map matcher ended with an error: %s", type(result).__name__)
        if nc:
            await nc.drain()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raise SystemExit(0 if asyncio.run(run()) else 1)


if __name__ == "__main__":
    main()
