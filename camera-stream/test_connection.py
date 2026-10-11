"""Connection diagnostics must terminate without opening the camera."""
import asyncio
from contextlib import redirect_stderr
import io
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import camera_nats as camera


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_closed_port_fails_promptly_without_nats_tracebacks(self):
        # Reserve a port without listening, so another test cannot take it.
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            port = reserved.getsockname()[1]
            errors = io.StringIO()
            started = time.monotonic()
            with redirect_stderr(errors):
                with self.assertRaisesRegex(camera.CameraError, 'connection refused'):
                    await camera.connect(f'nats://127.0.0.1:{port}')
            self.assertLess(time.monotonic()-started, 6)
            self.assertEqual(errors.getvalue(), '')

    async def test_stalled_broker_has_bounded_handshake(self):
        clients = []

        def accept(reader, writer):
            clients.append((reader, writer))

        server = await asyncio.start_server(accept, '127.0.0.1', 0)
        try:
            port = server.sockets[0].getsockname()[1]
            with self.assertRaises(camera.CameraError):
                await asyncio.wait_for(camera.connect(f'nats://127.0.0.1:{port}'), 6)
        finally:
            server.close()
            for _, writer in clients:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), 1)
            await server.wait_closed()

    async def test_missing_receiver_closes_connection_before_capture(self):
        nc = SimpleNamespace(jetstream=lambda: None, subscribe=AsyncMock(), flush=AsyncMock(),
            request=AsyncMock(side_effect=camera.nats.errors.NoRespondersError()), close=AsyncMock())
        args = SimpleNamespace(url='unused', run='test', mode='core')
        with patch.object(camera, 'connect', AsyncMock(return_value=nc)), \
             patch.object(camera.asyncio, 'create_subprocess_exec', AsyncMock()) as capture:
            with self.assertRaisesRegex(camera.CameraError, 'Start the Mac receiver first'):
                await camera.publish(args)
        nc.close.assert_awaited_once()
        capture.assert_not_awaited()

    async def test_check_success_does_not_start_camera(self):
        js = SimpleNamespace(account_info=AsyncMock())
        nc = SimpleNamespace(jetstream=lambda: js, close=AsyncMock(),
            request=AsyncMock(return_value=SimpleNamespace(data=str(time.monotonic_ns()).encode())))
        args = SimpleNamespace(url='unused', run='test', role='publish', mode='js-file')
        with patch.object(camera, 'connect', AsyncMock(return_value=nc)), \
             patch.object(camera.asyncio, 'create_subprocess_exec', AsyncMock()) as capture:
            await camera.check_connection(args)
        js.account_info.assert_awaited_once()
        nc.close.assert_awaited_once()
        capture.assert_not_awaited()

    async def test_jetstream_unavailable_has_clear_message(self):
        js = SimpleNamespace(account_info=AsyncMock(side_effect=camera.nats.errors.NoRespondersError()))
        nc = SimpleNamespace(jetstream=lambda: js)
        with self.assertRaisesRegex(camera.CameraError, 'JetStream is unavailable'):
            await camera.require_jetstream(nc)


class CliTests(unittest.TestCase):
    def test_connection_failure_exit_status_and_no_traceback(self):
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            port = reserved.getsockname()[1]
            result = subprocess.run([sys.executable, 'camera.py', 'publish', '--run', 'test',
                '--check', '--url', f'nats://127.0.0.1:{port}'], capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Cannot connect to NATS', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_invalid_duration_and_url(self):
        for option in (['--seconds', 'nan'], ['--url', 'http://localhost:4222'],
                       ['--url', 'nats://localhost:0']):
            result = subprocess.run([sys.executable, 'camera.py', 'publish', '--run', 'test',
                '--check', *option], capture_output=True, text=True, timeout=3)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
