"""Framed Pi TCP input."""
import asyncio
import logging
import re
import struct

log = logging.getLogger('argos.video.ingress')
MAX_JPEG = 4 * 1024**2


class TcpIngress:
    def __init__(self, callback):
        self.callback = callback
        self.server = None
        self.tasks = set()
        self.runs = set()

    @property
    def connected(self):
        return bool(self.server and self.server.is_serving())

    async def start(self, host='0.0.0.0', port=8091):
        self.server = await asyncio.start_server(self.client, host, port, limit=256)

    async def client(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        run = None
        owned = False
        previous = 0
        reading_header = True
        try:
            if len(self.tasks) > 2:
                raise ValueError('Only two camera connections are supported')
            hello = await asyncio.wait_for(reader.readline(), 5)
            match = re.fullmatch(rb'ARGOS1 ([A-Za-z0-9_-]{1,100})\n', hello)
            if not match:
                raise ValueError('Invalid camera handshake')
            run = match[1].decode()
            if run in self.runs:
                raise ValueError('Run is already connected')
            self.runs.add(run)
            owned = True
            writer.write(b'OK\n')
            await writer.drain()
            previous = 0
            while True:
                reading_header = True
                header = await asyncio.wait_for(reader.readexactly(12), 10)
                reading_header = False
                length, sequence = struct.unpack('!IQ', header)
                if not 4 <= length <= MAX_JPEG or sequence <= previous:
                    raise ValueError('Invalid camera frame length or sequence')
                jpeg = await asyncio.wait_for(reader.readexactly(length), 10)
                if not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
                    raise ValueError('Invalid camera JPEG')
                previous = sequence
                await self.callback(run, sequence, jpeg)
        except asyncio.IncompleteReadError as error:
            if owned and reading_header and not error.partial:
                writer.write(f'DONE {previous}\n'.encode())
                try:
                    await writer.drain()
                except ConnectionError:
                    pass
        except (ValueError, TimeoutError, ConnectionError) as error:
            log.warning('Camera disconnected: %s', error)
        finally:
            if owned:
                self.runs.discard(run)
            self.tasks.discard(task)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

