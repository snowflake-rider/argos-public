import argparse
import asyncio
import logging
import os
import signal

from psycopg.conninfo import make_conninfo

from .consumer import subscribe


async def run(args):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    worker = await subscribe(args.dsn, args.nats_url.split(","), args.subject,
                             args.stream, args.durable, os.environ.get("NATS_TOKEN"),
                             args.expected_user_id)
    waiter = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait([waiter, worker.task], return_when=asyncio.FIRST_COMPLETED)
    finally:
        waiter.cancel()
        await worker.close()


def main():
    parser = argparse.ArgumentParser(description="Receive binary GpsBatch messages over NATS JetStream")
    default_dsn = "dbname=argos"
    if "POSTGRES_USER" in os.environ:
        default_dsn = make_conninfo(dbname="argos", user=os.environ["POSTGRES_USER"],
                                    password=os.environ.get("POSTGRES_PASSWORD", ""))
    parser.add_argument("--dsn", default=os.environ.get("ARGOS_DATABASE_URL", default_dsn),
                        help="PostgreSQL DSN (prefer ARGOS_DATABASE_URL or PG* environment variables)")
    parser.add_argument("--nats-url", default=os.environ.get("NATS_URL", "nats://127.0.0.1:4222"))
    # No defaults: a missing stream is created, so a wrong name must not pass silently.
    for flag, variable in (("--subject", "NATS_SUBJECT"), ("--stream", "NATS_STREAM"),
                           ("--durable", "NATS_DURABLE")):
        parser.add_argument(flag, default=os.environ.get(variable),
                            required=variable not in os.environ)
    parser.add_argument("--expected-user-id", type=int,
                        default=os.environ.get("ARGOS_EXPECTED_USER_ID"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
