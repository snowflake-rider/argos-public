#!/usr/bin/env python3
"""RYLR896 UART receiver and one-shot sender for Argos Pi 5."""
import argparse
import json
import time
from datetime import datetime, timezone

import serial


def parse_received(line):
    sender, length, rest = line[len(b'+RCV='):].split(b',', 2)
    length = int(length)
    payload = rest[:length]
    if len(payload) != length or rest[length:length + 1] != b',':
        raise ValueError('Payload length does not match the received frame')
    signal = rest[length + 1:].decode('ascii').split(',')
    if signal[-1] == '':
        signal.pop()  # Some firmware versions append a trailing comma.
    if len(signal) != 2:
        raise ValueError('Expected RSSI and SNR after the payload')
    result = {
        'time': datetime.now(timezone.utc).isoformat(),
        'sender': int(sender), 'length': length,
        'payload': payload.decode('utf-8', errors='replace'),
        'rssi_dbm': int(signal[0]), 'snr_reported': int(signal[1]),
    }
    parts = result['payload'].split(',')
    if len(parts) == 5 and parts[0] == 'D':
        try:
            result['sensor'] = {
                'sequence': int(parts[1]), 'temperature_c': float(parts[2]),
                'humidity_percent': float(parts[3]), 'brightness_percent': float(parts[4]),
            }
        except ValueError:
            result['sensor_parse_error'] = 'Invalid numeric sensor field'
    return result


class Radio:
    def __init__(self, port):
        self.port = port
        self.buffer = bytearray()
        self.received = 0

    def read_line(self):
        while b'\n' not in self.buffer:
            chunk = self.port.read(self.port.in_waiting or 1)
            if not chunk:
                return None
            self.buffer.extend(chunk)
            if len(self.buffer) > 8192:
                self.buffer.clear()
                raise RuntimeError('UART framing overflow; check baud rate')
        line, _, remainder = self.buffer.partition(b'\n')
        self.buffer = bytearray(remainder)
        return bytes(line).rstrip(b'\r')

    def handle_received(self, line):
        if not line.startswith(b'+RCV='):
            return False
        try:
            message = parse_received(line)
            self.received += 1
            print(json.dumps(message, ensure_ascii=False), flush=True)
        except (ValueError, UnicodeError) as exc:
            print(json.dumps({'receive_error': str(exc), 'raw': repr(line)}), flush=True)
        return True

    def command(self, command, prefix=b'+OK', timeout=3):
        self.port.write(command.encode('ascii') + b'\r\n')
        self.port.flush()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self.read_line()
            if not line or self.handle_received(line):
                continue
            if line.startswith(b'+ERR='):
                raise RuntimeError(f'{command}: {line.decode("ascii", errors="replace")}')
            if line.startswith(prefix):
                return line.decode('ascii')
        raise TimeoutError(f'No response to {command}')

    def configure(self):
        print('AT:', self.command('AT'), flush=True)
        settings = [('MODE', '0'), ('ADDRESS', '2'), ('NETWORKID', '6'),
                    ('BAND', '920900000'), ('PARAMETER', '9,7,1,4')]
        for key, desired in settings:
            prefix = f'+{key}='
            current = self.command(f'AT+{key}?', prefix.encode())
            if current != prefix + desired:
                self.command(f'AT+{key}={desired}')
                current = self.command(f'AT+{key}?', prefix.encode())
                if current != prefix + desired:
                    raise RuntimeError(f'Setting verification failed: {current}')
            print(current, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='/dev/ttyAMA0')
    parser.add_argument('--baud', type=int, default=115200)
    parser.add_argument('--send', help='Send this ASCII payload once, then receive')
    parser.add_argument('--to', type=int, default=1, help='Destination address (default: STM32, 1)')
    parser.add_argument('--duration', type=float, default=0, help='Receive seconds; 0 means until Ctrl+C')
    parser.add_argument('--no-config', action='store_true', help='Keep current radio settings')
    args = parser.parse_args()
    if not 0 <= args.to <= 65535 or args.duration < 0:
        parser.error('Address must be 0..65535 and duration must be nonnegative')
    if args.send is not None:
        try:
            payload = args.send.encode('ascii')
        except UnicodeEncodeError:
            parser.error('Send payload must be ASCII')
        if not 1 <= len(payload) <= 240 or b'\r' in payload or b'\n' in payload:
            parser.error('Send payload must be 1..240 bytes without CR/LF')
    try:
        with serial.Serial(args.port, args.baud, timeout=0.2, write_timeout=2, exclusive=True) as port:
            radio = Radio(port)
            if not args.no_config:
                radio.configure()
            if args.send is not None:
                reply = radio.command(f'AT+SEND={args.to},{len(payload)},{args.send}', timeout=10)
                print(f'TX to {args.to}: {args.send!r}; module response {reply} (peer delivery unverified)', flush=True)
            print(f'Listening on {args.port} at {args.baud} baud; Ctrl+C to stop.', flush=True)
            deadline = time.monotonic() + args.duration if args.duration else float('inf')
            try:
                while time.monotonic() < deadline:
                    line = radio.read_line()
                    if line and not radio.handle_received(line):
                        print('MODULE:', line.decode('ascii', errors='replace'), flush=True)
            except KeyboardInterrupt:
                pass
            print(f'Received {radio.received} packet(s).', flush=True)
    except (serial.SerialException, OSError, RuntimeError, TimeoutError) as exc:
        parser.exit(1, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
