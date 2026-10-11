#!/usr/bin/env python3
"""Read/configure EBYTE EWM550-7G9T10SP USB UART ranging modules."""

import argparse
from datetime import datetime, timezone
import json
import math
import re
import sys
import time


PACKET = re.compile(
    r"(?P<sleep>L)?P(?P<slot>[0-4])?,(?P<peer>[0-9A-Fa-f]{4}),"
    r"(?P<distance>-?\d+(?:\.\d+)?)cm(?:,(?P<snr>-?\d+(?:\.\d+)?)dB)?"
)


def parse_reading(line):
    """Return a ranging sample, or None for status/RSSI/malformed lines."""
    match = PACKET.fullmatch(line.strip())
    if not match:
        return None
    distance = float(match['distance'])
    if not math.isfinite(distance) or distance < 0:
        return None
    snr = float(match['snr']) if match['snr'] is not None else None
    if snr is not None and not math.isfinite(snr):
        return None
    # 7530-0-11 prints the 16-bit address low byte first: configured AA02
    # appears as 02AA. Keep both representations for auditing raw readings.
    raw_peer = match['peer'].upper()
    peer = raw_peer[2:] + raw_peer[:2]
    return dict(peer_address=peer, peer_address_raw=raw_peer, distance_cm=distance,
                distance_m=distance / 100, snr_db=snr,
                slot=int(match['slot']) if match['slot'] is not None else None,
                sleep_mode=bool(match['sleep']))


def address(value):
    if not re.fullmatch(r'[0-9A-Fa-f]{4}', value):
        raise argparse.ArgumentTypeError('address must contain four hex digits')
    return value.upper()


class Module:
    def __init__(self, port):
        self.port = port

    def command(self, command, expected=None, timeout=1.0):
        self.port.reset_input_buffer()
        # Firmware 7530-0-11 rejects CR/LF on setters (+ERROR 2), although
        # queries tolerate it. Responses themselves are CRLF-delimited.
        self.port.write(command.encode('ascii'))
        self.port.flush()
        response = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            response.extend(self.port.read(4096))
            if len(response) > 16384:
                raise RuntimeError('oversized AT response')
        lines = response.decode('ascii', errors='replace').splitlines()
        if expected is not None and not any(line.startswith(expected) for line in lines):
            raise RuntimeError(f'{command}: expected {expected!r}, received {lines!r}')
        return lines

    def enter(self):
        self.command('+++', 'AT_MODE')

    def inspect(self):
        result = {}
        for key, prefix in [('ROLE', 'ROLE:'), ('CH', 'CH:'),
                            ('SRCADDR', 'SRC_ADDR:'), ('DSTADDR', 'DST_ADDR'),
                            ('RESPONDER_NUM', 'RESPONDER_NUM:'), ('INTV', 'INTV:')]:
            # RESPONDER_NUM is absent on the old, incompatible one-to-one firmware.
            result[key] = self.command(f'AT+{key}=?', None if key == 'RESPONDER_NUM' else prefix)
        result['VERSION'] = self.command('AT+VERSION')
        return result

    def configure(self, role, source, peer, channel, interval):
        before = self.inspect()
        print(json.dumps({'event': 'configuration_before', 'settings': before}), file=sys.stderr)
        if not before['RESPONDER_NUM']:
            raise RuntimeError('one-to-many firmware required; RESPONDER_NUM query failed')
        desired = [('ROLE', str(role)), ('CH', str(channel)),
                   ('RESPONDER_NUM', '1'), ('SRCADDR', source),
                   ('DSTADDR', peer + '0000' * 4), ('INTV', str(interval))]
        for key, value in desired:
            self.command(f'AT+{key}={value}', '+OK')
        after = self.inspect()
        expected = {'ROLE': [f'ROLE:{role}'], 'CH': [f'CH:{channel}'],
                    'SRCADDR': [f'SRC_ADDR:{source}'],
                    'RESPONDER_NUM': ['RESPONDER_NUM:1'], 'INTV': [f'INTV:{interval}']}
        for key, lines in expected.items():
            if after[key] != lines:
                raise RuntimeError(f'{key} readback mismatch: {after[key]!r}')
        destinations = after['DSTADDR']
        if destinations != [f'DST_ADDR{i + 1}:{value}' for i, value in
                            enumerate([peer, '0000', '0000', '0000', '0000'])]:
            if destinations != [f'DST_ADDR:{peer}' + '0000' * 4]:
                raise RuntimeError(f'DSTADDR readback mismatch: {destinations!r}')
        # The manual requires a module reset to apply changed parameters.
        reset_response = self.command('AT+RESET')
        time.sleep(1)
        print(json.dumps({'event': 'configured', 'settings': after,
                          'reset_response': reset_response}), file=sys.stderr)
        return after


def lines_from_port(port, duration):
    pending = bytearray()
    deadline = time.monotonic() + duration if duration else math.inf
    while time.monotonic() < deadline:
        pending.extend(port.read(4096))
        while b'\n' in pending:
            line, _, rest = pending.partition(b'\n')
            pending = bytearray(rest)
            yield line.decode('ascii', errors='replace').strip()
        if len(pending) > 4096:
            pending.clear()
            print('Discarded oversized unterminated serial frame', file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', help='explicit /dev/serial/by-id/... path')
    parser.add_argument('--baud', type=int, default=921600)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('ports', help='list USB serial candidates without opening them')
    commands.add_parser('inspect', help='query settings, then return to ranging mode')
    config = commands.add_parser('configure', help='persist one-peer settings and reset module')
    config.add_argument('--role', choices=['initiator', 'responder'], required=True)
    config.add_argument('--address', type=address, required=True)
    config.add_argument('--peer', type=address, required=True)
    config.add_argument('--channel', type=int, choices=[5, 9], default=9)
    config.add_argument('--interval-ms', type=int, default=500)
    read = commands.add_parser('read', help='stream timestamped JSON lines to stdout')
    read.add_argument('--duration', type=float, default=0, help='seconds; zero runs until interrupted')
    read.add_argument('--peer', type=address, help='only count this peer toward --require-range')
    read.add_argument('--require-range', action='store_true', help='exit 2 if no matching range was received')
    args = parser.parse_args(argv)
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        parser.error('install python3-serial or pip install -r requirements-uwb.txt')
    if args.action == 'ports':
        for p in list_ports.comports():
            print(json.dumps(dict(port=p.device, description=p.description,
                                  vid=p.vid, pid=p.pid, serial_number=p.serial_number)))
        return 0
    if not args.port:
        parser.error('--port is required; ports are never auto-selected')
    if args.action == 'configure' and (args.address == args.peer or not 30 <= args.interval_ms <= 2000):
        parser.error('use distinct addresses and an interval between 30 and 2000 ms')
    if args.action == 'read' and (not math.isfinite(args.duration) or args.duration < 0):
        parser.error('--duration must be a finite, nonnegative number')
    if args.action == 'read' and args.require_range and not args.duration:
        parser.error('--require-range needs a positive --duration')
    try:
        with serial.Serial(port=None, baudrate=args.baud, timeout=.1,
                           write_timeout=2, exclusive=True) as port:
            port.dtr = False
            port.rts = False
            port.port = args.port
            port.open()
            module = Module(port)
            if args.action in ('inspect', 'configure'):
                try:
                    module.enter()
                    if args.action == 'inspect':
                        print(json.dumps(module.inspect()))
                    else:
                        module.configure(int(args.role == 'initiator'), args.address,
                                         args.peer, args.channel, args.interval_ms)
                finally:
                    module.command('AT+EXIT', timeout=.2)
                return 0
            count = 0
            for line in lines_from_port(port, args.duration):
                if not line:
                    continue
                sample = parse_reading(line)
                event = {'timestamp': datetime.now(timezone.utc).isoformat(),
                         'port': args.port, 'raw': line,
                         'event': 'range' if sample is not None else 'serial'}
                if sample is not None:
                    event.update(sample)
                    if args.peer is None or sample['peer_address'] == args.peer:
                        count += 1
                print(json.dumps(event), flush=True)
            print(json.dumps({'event': 'summary', 'matching_ranges': count}), file=sys.stderr)
            return 2 if args.require_range and not count else 0
    except KeyboardInterrupt:
        return 130
    except (serial.SerialException, OSError, RuntimeError) as exc:
        print(f'UWB error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
