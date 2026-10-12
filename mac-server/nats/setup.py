#!/usr/bin/env python3
"""Create private broker credentials, start the broker, create its streams, start ingest."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import subprocess
import time

import nats
from nats.js.api import ConsumerConfig, AckPolicy, RetentionPolicy, StorageType, DiscardPolicy
from nats.js.errors import NotFoundError

ROOT = Path(__file__).resolve().parent
SECRETS = Path.home() / '.config/argos/jetstream'


def credentials():
    SECRETS.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(SECRETS, 0o700)
    roles = ('admin', 'ingest', 'recorder', 'rider1', 'rider2')
    users = []
    for role in roles:
        path = SECRETS / (role + '.json')
        if not path.exists():
            path.write_text(json.dumps({'user': role, 'password': secrets.token_urlsafe(32)}))
        # The parent directory is private. Individual read-only Docker bind mounts
        # must be readable by the containers' unprivileged UIDs.
        os.chmod(path, 0o644)
        value = json.loads(path.read_text())
        if role in ('admin', 'ingest'):
            pub, sub = ['>'], ['>']
        elif role in ('rider1', 'rider2'):
            pub, sub = [f'argos.{role}.gps.batch'], [f'_INBOX.{role}.>']
        elif role == 'recorder':
            pub, sub = ['argos.video.segment.available'], ['_INBOX.recorder.>']
        users.append(dict(value, permissions={'publish': {'allow': pub}, 'subscribe': {'allow': sub}}))
    config = {'server_name': 'argos-mac', 'port': 4222, 'max_payload': 1048576,
              'jetstream': {'store_dir': '/data', 'max_file_store': 4 * 1024**3},
              'authorization': {'users': users}}
    (SECRETS / 'server.conf').write_text(json.dumps(config, indent=2))
    os.chmod(SECRETS / 'server.conf', 0o644)


async def provision(url='nats://127.0.0.1:4222'):
    """Create the three streams and the events consumer when missing.

    argos-ingest does not create streams: it exits until they exist. It does
    create its own GPS consumers (rider1-postgres, rider2-postgres).
    """
    nc = await nats.connect(url, **json.loads((SECRETS / 'admin.json').read_text()))
    js = nc.jetstream()
    try:
        specifications = [
            ('ARGOS_RIDER1_GPS', ['argos.rider1.gps.batch'], 1024**3, 86400, RetentionPolicy.LIMITS),
            ('ARGOS_RIDER2_GPS', ['argos.rider2.gps.batch'], 1024**3, 86400, RetentionPolicy.LIMITS),
            ('ARGOS_EVENTS', ['argos.video.segment.available'], 256*1024**2, 7*86400, RetentionPolicy.LIMITS),
        ]
        for name, subjects, size, age, retention in specifications:
            try:
                existing = await js.stream_info(name)
                if existing.config.subjects != subjects or existing.config.retention != retention:
                    raise RuntimeError(f'{name} has a different configuration; inspect it before changing')
            except NotFoundError:
                await js.add_stream(name=name, subjects=subjects, storage=StorageType.FILE,
                    max_bytes=size, max_age=age, retention=retention, discard=DiscardPolicy.NEW,
                    max_msg_size=1048576, duplicate_window=1200, num_replicas=1)
        for stream, durable, subject in [('ARGOS_EVENTS','events-postgres','>')]:
            try:
                await js.consumer_info(stream, durable)
            except NotFoundError:
                await js.add_consumer(stream, ConsumerConfig(durable_name=durable,
                    filter_subject=subject, ack_policy=AckPolicy.EXPLICIT, ack_wait=120,
                    max_ack_pending=32, max_deliver=-1))
        print('JetStream provisioned: rider GPS, recording events.')
    finally:
        await nc.close()


if __name__ == '__main__':
    credentials()
    compose = ['docker', 'compose', '-f', str(ROOT / 'compose.yaml')]
    # The broker first, reloading its configuration in case the credentials changed.
    subprocess.run([*compose, 'up', '-d', 'nats'], check=True)
    subprocess.run([*compose, 'kill', '-s', 'HUP', 'nats'], check=True)
    # Short bounded readiness retries cover broker recreation.
    for attempt in range(15):
        try:
            asyncio.run(provision())
            break
        except (OSError, nats.errors.NoServersError):
            if attempt == 14:
                raise
            time.sleep(1)
    # Then ingest, whose consumers need the streams to exist.
    subprocess.run([*compose, 'up', '-d', '--build'], check=True)
