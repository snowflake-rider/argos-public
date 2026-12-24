import argparse
import ipaddress
import logging
from pathlib import Path
import signal

from waitress import serve

from .app import create_app
from .clients import EnvironmentStore, GpsClient, NaverClient
from .config import PRIVATE_DIR, read_env
from .phone import PhoneSubscriber


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--config-dir", type=Path, default=PRIVATE_DIR)
    args = parser.parse_args()
    if not ipaddress.ip_address(args.bind).is_private or ipaddress.ip_address(args.bind).is_unspecified:
        parser.error("bind must be a specific private or loopback address")
    settings = read_env(args.config_dir / "server.env")
    source = read_env(Path.home() / ".config/argos/api/api.env")
    database = args.config_dir / "db.env"
    # Created by server/nats/setup.py; without it the feed reads the database only.
    broker = Path.home() / ".config/argos/jetstream/stm32-subscriber.json"
    logging.basicConfig(level=logging.WARNING)
    phone = PhoneSubscriber("nats://127.0.0.1:4222", broker) if broker.exists() else None

    def stop(signum, frame):
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, stop)
        app = create_app(GpsClient(source["ARGOS_API_TOKEN"]), NaverClient(args.config_dir / "naver.env"),
                         settings["ARGOS_REVERSE_TOKEN"],
                         environment=EnvironmentStore(database) if database.exists() else None, phone=phone)
        print(f"Argos reverse geocoding API listening on {args.bind}:{args.port}", flush=True)
        serve(app, host=args.bind, port=args.port, threads=4, channel_timeout=60,
              max_request_header_size=8192, max_request_body_size=0, clear_untrusted_proxy_headers=True)
    except KeyboardInterrupt:
        pass
    finally:
        if phone:
            phone.close()


if __name__ == "__main__":
    main()
