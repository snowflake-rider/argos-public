import asyncio
import struct
import unittest
from unittest.mock import AsyncMock
from ingress import TcpIngress, MAX_JPEG


class IngressTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.callback = AsyncMock()
        self.ingress = TcpIngress(self.callback)
        await self.ingress.start('127.0.0.1', 0)
        self.port = self.ingress.server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        await self.ingress.close()

    async def connect(self, run='test'):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        self.addAsyncCleanup(writer.wait_closed)
        self.addCleanup(writer.close)
        writer.write(f'ARGOS1 {run}\n'.encode())
        await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.readexactly(3), 1), b'OK\n')
        return reader, writer

    async def test_fragmented_frame_arrives_once_and_duplicate_sequence_is_rejected(self):
        reader, writer = await self.connect()
        jpeg = b'\xff\xd8test\xff\xd9'
        wire = struct.pack('!IQ', len(jpeg), 1) + jpeg
        writer.write(wire[:7]); await writer.drain()
        await asyncio.sleep(.01)
        self.callback.assert_not_awaited()
        writer.write(wire[7:]); await writer.drain()
        async def delivered():
            while not self.callback.await_count:
                await asyncio.sleep(.01)
        await asyncio.wait_for(delivered(), 1)
        self.callback.assert_awaited_once_with('test', 1, jpeg)
        writer.write(wire); await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(), 1), b'')
        self.callback.assert_awaited_once()

    async def test_clean_eof_acknowledges_last_frame_before_tunnel_closes(self):
        reader, writer = await self.connect()
        jpeg = b'\xff\xd8test\xff\xd9'
        writer.write(struct.pack('!IQ', len(jpeg), 7)+jpeg)
        await writer.drain()
        writer.write_eof()
        self.assertEqual(await asyncio.wait_for(reader.read(), 1), b'DONE 7\n')
        self.callback.assert_awaited_once_with('test', 7, jpeg)

    async def test_oversize_rejected_before_reading_body(self):
        reader, writer = await self.connect()
        writer.write(struct.pack('!IQ', MAX_JPEG+1, 1)); await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(), 1), b'')
        self.callback.assert_not_awaited()

    async def test_reused_run_rejected_without_evicting_original(self):
        _, first = await self.connect()
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        try:
            writer.write(b'ARGOS1 test\n'); await writer.drain()
            self.assertEqual(await asyncio.wait_for(reader.read(), 1), b'')
            self.assertIn('test', self.ingress.runs)
            first.close()
            await first.wait_closed()
        finally:
            writer.close(); await writer.wait_closed()

    async def test_partial_frame_disconnect_never_reaches_recorder(self):
        _, writer = await self.connect()
        writer.write(struct.pack('!IQ', 100, 1)+b'partial'); await writer.drain()
        writer.close(); await writer.wait_closed()
        await asyncio.sleep(.02)
        self.callback.assert_not_awaited()
