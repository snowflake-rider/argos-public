import os
import signal

from waitress import create_server

from .app import create_app
from .phone_feed import PhoneFeed
from .store import Store
from .google_auth import GoogleIdentity


def main():
    token = os.environ.get("ARGOS_API_TOKEN", "")
    web_token = os.environ.get("ARGOS_WEB_RIDE_TOKEN") or None
    # Validate credentials before starting pool workers.
    create_app(None, token, web_ride_token=web_token)
    store = Store(os.environ.get("ARGOS_DATABASE_URL", ""))
    identity = GoogleIdentity(os.environ.get('ARGOS_IOS_GOOGLE_CLIENT_ID', ''))
    server = None
    feed = PhoneFeed.from_environment()
    try:
        server = create_server(create_app(store, token, identity, feed, web_ride_token=web_token),
                               host=os.getenv("ARGOS_API_HOST", "127.0.0.1"),
                               port=int(os.getenv("ARGOS_API_PORT", "8767")),
                               threads=6, connection_limit=100,
                               # Must admit the largest route (a 200-point phone GPS batch);
                               # Flask keeps every other route at 4096.
                               max_request_header_size=16384, max_request_body_size=65536,
                               channel_timeout=30, ident="Argos")

        def stop(signum, frame):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, stop)
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        if server:
            server.close()
            server.task_dispatcher.shutdown(timeout=10)
        store.close()
        if feed:
            feed.close()


if __name__ == "__main__":
    main()
