#!/usr/bin/env python3
"""Continuously probe STM32 address 1 and persist every received LoRa packet."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import signal
import time
import uuid

import serial
from lora_uart import Radio, parse_received


def now():
    return datetime.now(timezone.utc).isoformat()


def save_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


class Monitor(Radio):
    def __init__(self, port, output, interval=5, receive_only=False):
        super().__init__(port)
        self.output = Path(output)
        (self.output / 'packets').mkdir(parents=True, exist_ok=True)
        self.interval = interval
        self.receive_only = receive_only
        self.run_id = uuid.uuid4().hex[:12]
        self.started_at = now()
        self.pending = {}
        self.sent = self.acknowledged = self.timeouts = self.late_acks = 0
        self.last_ack_mono = None
        self.last_ack_at = self.last_receive_at = self.last_send_at = None
        self.last_error = None

    def expire(self):
        stamp = time.monotonic()
        for payload, probe in list(self.pending.items()):
            if stamp - probe['monotonic'] >= 4 and not probe['resolved']:
                probe['resolved'] = 'timeout'
                self.timeouts += 1
            if stamp - probe['monotonic'] > 120:
                del self.pending[payload]

    def snapshot(self, state=None):
        age = None if self.last_ack_mono is None else time.monotonic() - self.last_ack_mono
        if state is None:
            state = 'connected' if age is not None and age <= 20 else 'no_recent_ack'
            if self.receive_only:
                state = 'listening'
        save_json(self.output / 'status.json', {
            'updated_at': now(), 'started_at': self.started_at, 'run_id': self.run_id,
            'state': state, 'receive_only': self.receive_only,
            'probe_interval_seconds': None if self.receive_only else self.interval,
            'ack_timeout_seconds': 4, 'pi_address': 2, 'stm32_address': 1,
            'probes_sent': self.sent, 'acks_received': self.acknowledged,
            'ack_timeouts': self.timeouts, 'late_acks': self.late_acks,
            'packets_received': self.received, 'last_send_at': self.last_send_at,
            'last_receive_at': self.last_receive_at, 'last_ack_at': self.last_ack_at,
            'seconds_since_last_ack': None if age is None else round(age, 1),
            'last_error': self.last_error,
            'note': 'Counters reset on service restart. Missing ACK does not prove STM32 missed the probe. Check updated_at and Mac sync-status.json for freshness.',
        })

    def handle_received(self, line):
        if not line.startswith(b'+RCV='):
            return False
        try:
            message = parse_received(line)
        except (ValueError, UnicodeError) as exc:
            self.last_error = f'Invalid receive frame: {exc}'
            print(self.last_error, flush=True)
            return True
        self.received += 1
        self.last_receive_at = message['time']
        message.update(run_id=self.run_id, confirmed_stm32_received=False)
        payload = message['payload']
        probe = self.pending.get(payload[4:]) if payload.startswith('ACK:') else None
        if message['sender'] == 1 and probe is not None:
            message.update(confirmed_stm32_received=True,
                           probe_sequence=probe['sequence'], probe_sent_at=probe['sent_at'],
                           round_trip_ms=round((time.monotonic() - probe['monotonic']) * 1000, 1),
                           duplicate_ack=probe['resolved'] == 'ack',
                           late_ack=probe['resolved'] == 'timeout')
            if probe['resolved'] != 'ack':
                self.acknowledged += 1
                if probe['resolved'] == 'timeout':
                    self.late_acks += 1
                probe['resolved'] = 'ack'
            self.last_ack_mono = time.monotonic()
            self.last_ack_at = message['time']
        filename = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '_' + uuid.uuid4().hex[:8] + '.json'
        save_json(self.output / 'packets' / filename, message)
        save_json(self.output / 'latest.json', message)
        print(json.dumps(message, ensure_ascii=False), flush=True)
        return True

    def send_probe(self):
        if self.receive_only:
            return
        self.sent += 1
        payload = f'PING,{self.run_id},{self.sent}'
        self.last_send_at = now()
        self.pending[payload] = {'sequence': self.sent, 'sent_at': self.last_send_at,
                                 'monotonic': time.monotonic(), 'resolved': False}
        self.command(f'AT+SEND=1,{len(payload.encode())},{payload}', timeout=3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=str(Path(__file__).resolve().parent / 'received'))
    parser.add_argument('--port', default='/dev/ttyAMA0')
    parser.add_argument('--receive-only', action='store_true', help='Read UART only; no configuration commands or radio probes')
    args = parser.parse_args()
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with serial.Serial(args.port, 115200, timeout=0.1, write_timeout=2, exclusive=True) as port:
        monitor = Monitor(port, args.output, receive_only=args.receive_only)
        try:
            if not args.receive_only:
                monitor.snapshot('configuring')
                monitor.configure()
            next_send = next_status = 0
            while not stopping:
                stamp = time.monotonic()
                monitor.expire()
                if not args.receive_only and stamp >= next_send:
                    monitor.send_probe()
                    next_send = time.monotonic() + monitor.interval
                line = monitor.read_line()
                if line and not monitor.handle_received(line):
                    print('MODULE:', repr(line), flush=True)
                if stamp >= next_status:
                    monitor.snapshot()
                    next_status = stamp + 1
            monitor.snapshot('stopped')
        except Exception as exc:
            monitor.last_error = str(exc)
            monitor.snapshot('error')
            raise


if __name__ == '__main__':
    main()
