"""Container entry point: `python -m argos_ingest.service`.

One process runs three workers:
- a GPS consumer for each rider (consumer.py), writing app.gps_points;
- the map matcher (matcher.py), reading raw GPS and writing matched points.

Settings come from the environment (see mac-server/nats/compose.yaml).
"""
import asyncio
import json
import logging
import os
from pathlib import Path
import signal

from . import db, matcher
from .config import RIDERS
from .consumer import subscribe

log = logging.getLogger(__name__)


async def run():
    """Return True after a requested stop, False when a worker ended on its own."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    servers = os.environ["NATS_URL"].split(",")
    credentials = json.loads(Path(os.environ["NATS_AUTH_FILE"]).read_text())
    dsn = db.DSN
    workers, tasks = [], []
    try:
        # Each rider keeps its own stream, durable consumer and enforced user ID.
        for rider in RIDERS:
            workers.append(await subscribe(
                dsn, servers, credentials,
                subject=f"argos.rider{rider}.gps.batch",
                stream=f"ARGOS_RIDER{rider}_GPS",
                durable=f"rider{rider}-postgres",
                expected_user_id=rider))
        tasks.append(asyncio.create_task(matcher.run(stop, dsn)))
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
                log.error("Map matcher ended with an error: %s",
                          type(result).__name__)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raise SystemExit(0 if asyncio.run(run()) else 1)


if __name__ == "__main__":
    main()
