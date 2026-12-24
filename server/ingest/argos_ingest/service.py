"""Container entry point: `python -m argos_ingest.service`.

One process runs three workers:
- a GPS consumer for each rider (consumer.py), writing app.gps_points;
- the map matcher (matcher.py), reading raw GPS and writing matched points.

Settings come from the environment (see server/nats/compose.yaml).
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
    writers_done = asyncio.Event()
    connecting = None
    workers, tasks = [], []

    def request_stop():
        # NATS retries initial connection indefinitely. Interrupt only setup,
        # allowing any started consumer to finish its current transaction.
        if not stop.is_set() and connecting is not None:
            connecting.cancel()
        stop.set()
        for worker in workers:
            worker.stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, request_stop)
    servers = os.environ["NATS_URL"].split(",")
    credentials = json.loads(Path(os.environ["NATS_AUTH_FILE"]).read_text())
    dsn = db.DSN
    try:
        states = await matcher.prepare(stop, dsn)
        # Each rider keeps its own stream, durable consumer and enforced user ID.
        for rider in RIDERS:
            if stop.is_set():
                return True
            connecting = asyncio.create_task(subscribe(
                dsn, servers, credentials,
                subject=f"argos.rider{rider}.gps.batch",
                stream=f"ARGOS_RIDER{rider}_GPS",
                durable=f"rider{rider}-postgres",
                expected_user_id=rider, autostart=False))
            try:
                workers.append(await connecting)
            except asyncio.CancelledError:
                if stop.is_set():
                    return True
                raise
            finally:
                connecting = None
        if stop.is_set():
            return True
        # A failure preparing either stream must leave both backlogs for the
        # next startup, whose matcher skips points already committed by then.
        tasks.append(asyncio.create_task(matcher.run(writers_done, dsn, initial_states=states)))
        for worker in workers:
            worker.start()
        tasks.append(asyncio.create_task(stop.wait()))
        await asyncio.wait([*tasks, *(worker.task for worker in workers)],
                           return_when=asyncio.FIRST_COMPLETED)
        # One worker ending takes the process down so Docker restarts all of them.
        return stop.is_set()
    finally:
        request_stop()
        for worker in workers:
            try:
                await worker.close()
            except Exception:
                log.exception("GPS consumer ended with an error")
        # A transaction in progress at shutdown can commit while close() waits.
        writers_done.set()
        for result in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(result, Exception):
                log.error("Map matcher ended with an error: %s",
                          type(result).__name__)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raise SystemExit(0 if asyncio.run(run()) else 1)


if __name__ == "__main__":
    main()
