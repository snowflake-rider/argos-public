import argparse
import logging
from pathlib import Path
import signal

from .team import Team
from .server import create_server


def main():
    parser = argparse.ArgumentParser(description='Argos Pi API for the rider phone: team sharing and the rear radar snapshot')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--token-file', type=Path)
    args = parser.parse_args()
    token = args.token_file.read_text().strip() if args.token_file else None
    if args.token_file and (not token or not token.isascii() or any(c.isspace() for c in token)):
        parser.error('token file must contain one nonempty ASCII token')
    if args.host not in ('127.0.0.1', 'localhost') and not token:
        parser.error('LAN access requires --token-file')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    server = create_server(args.host, args.port, token, team=Team.load())

    def shutdown(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    logging.info('Listening on %s:%s', args.host,args.port)
    try:
        server.serve_forever(poll_interval=.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
