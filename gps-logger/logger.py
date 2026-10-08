#!/usr/bin/env python3
"""USB NMEA recorder with an optional local GPSD backend."""
import argparse
import csv
import io
import json
import logging
import os
from pathlib import Path
import select
import signal
import termios
import time
import tty
from datetime import datetime, timezone
from uuid import uuid4

DEVICE = '/dev/serial/by-id/usb-u-blox_AG_-_www.u-blox.com_u-blox_GNSS_receiver-if00'
FIELDS = ['recorded_at', 'connected', 'nmea_fresh', 'fix_valid', 'gps_time_utc',
          'gps_date_ddmmyy', 'latitude', 'longitude', 'altitude_m', 'speed_kmh',
          'course_deg', 'satellites_used', 'hdop', 'fix_quality']


def number(value):
    try:
        return float(value) if value else None
    except ValueError:
        return None


def coordinate(value, hemisphere):
    value = number(value)
    if value is None or hemisphere not in ('N', 'S', 'E', 'W'):
        return None
    degrees = int(value // 100)
    minutes = value - degrees * 100
    if minutes >= 60 or degrees > (90 if hemisphere in ('N', 'S') else 180):
        return None
    return round((degrees + minutes / 60) * (-1 if hemisphere in ('S', 'W') else 1), 8)


class Receiver:
    def __init__(self):
        self.messages = {}
        self.last_received = None

    def feed(self, line, now):
        if not line.startswith('$') or '*' not in line:
            return
        body, checksum = line[1:].rsplit('*', 1)
        actual = 0
        for char in body:
            actual ^= ord(char)
        try:
            if len(checksum) != 2 or actual != int(checksum, 16):
                return
        except ValueError:
            return
        fields = body.split(',')
        kind = fields[0][-3:]
        self.last_received = now
        if (kind == 'GGA' and len(fields) >= 15) or (kind == 'RMC' and len(fields) >= 12):
            self.messages[kind] = (now, fields, line)
        elif kind == 'GSV' and len(fields) >= 4:
            self.messages[fields[0] + ':' + fields[2]] = (now, fields, line)

    def reading(self, now, connected):
        row = dict.fromkeys(FIELDS)
        row.update(recorded_at=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                   connected=connected, fix_valid=False,
                   nmea_fresh=bool(connected and self.last_received is not None
                                   and now - self.last_received < 3))
        fresh = {k: v for k, v in self.messages.items() if connected and now-v[0] < 3}
        row['raw_nmea'] = [v[2] for v in fresh.values()]
        if 'GGA' in fresh:
            g = fresh['GGA'][1]
            quality = int(g[6]) if g[6].isdigit() else 0
            row.update(gps_time_utc=g[1] or None, fix_quality=quality,
                       satellites_used=int(g[7]) if g[7].isdigit() else None,
                       hdop=number(g[8]))
            if quality > 0:
                row.update(latitude=coordinate(g[2], g[3]), longitude=coordinate(g[4], g[5]),
                           altitude_m=number(g[9]) if g[10] == 'M' else None)
                row['fix_valid'] = row['latitude'] is not None and row['longitude'] is not None
        if 'RMC' in fresh:
            r = fresh['RMC'][1]
            if 'GGA' not in fresh:
                row['gps_time_utc'] = r[1] or None
                if r[2] == 'A':
                    row.update(latitude=coordinate(r[3], r[4]), longitude=coordinate(r[5], r[6]))
                    row['fix_valid'] = row['latitude'] is not None and row['longitude'] is not None
            if r[1] and row['gps_time_utc'] and r[1][:6] == row['gps_time_utc'][:6]:
                row['gps_date_ddmmyy'] = r[9] or None
                if r[2] == 'A' and row['fix_valid']:
                    speed = number(r[7])
                    row.update(speed_kmh=round(speed*1.852, 3) if speed is not None else None,
                               course_deg=number(r[8]))
        return row


def atomic_write(path, text):
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w') as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


class Writer:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.session = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:6]
        self.minute = None
        self.rows = []

    def write(self, row):
        minute = row['recorded_at'][:16].replace(':', '').replace('-', '')
        if minute != self.minute:
            self.minute, self.rows = minute, []
        self.rows.append(row)
        stem = self.directory / (self.session + '_' + minute)
        atomic_write(stem.with_suffix('.json'), json.dumps(self.rows, indent=2, allow_nan=False) + '\n')
        output = io.StringIO()
        csv_writer = csv.DictWriter(output, fieldnames=FIELDS, extrasaction='ignore')
        csv_writer.writeheader()
        csv_writer.writerows(self.rows)
        atomic_write(stem.with_suffix('.csv'), output.getvalue())
        atomic_write(self.directory / 'latest.json', json.dumps(row, indent=2, allow_nan=False) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', default=DEVICE)
    parser.add_argument('--output', default=str(Path.home() / 'argos-pi/gps-logger/data'))
    parser.add_argument('--backend', choices=('nmea', 'gpsd'), default='nmea')
    parser.add_argument('--gpsd-port', type=int, default=2947)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    if args.backend == 'gpsd':
        from gpsd_backend import run
        run(args)
        return
    receiver, writer = Receiver(), Writer(args.output)
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    fd, previous, buffer = None, None, b''
    next_open, next_sample = 0, time.monotonic()

    def close():
        nonlocal fd, buffer, receiver
        if fd is not None:
            try:
                if previous is not None:
                    termios.tcsetattr(fd, termios.TCSANOW, previous)
            except (OSError, termios.error):
                pass
            os.close(fd)
        fd, buffer, receiver = None, b'', Receiver()

    try:
        while running:
            now = time.monotonic()
            if fd is None and now >= next_open:
                next_open = now + 5
                try:
                    fd = os.open(args.device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
                    previous = termios.tcgetattr(fd)
                    tty.setraw(fd)
                    logging.info('GPS connected: %s', args.device)
                except (OSError, termios.error) as error:
                    close()
                    logging.warning('Waiting for GPS: %s', error)
            if fd is not None:
                try:
                    ready, _, _ = select.select([fd], [], [], max(0, min(0.25, next_sample-now)))
                    if ready:
                        chunk = os.read(fd, 65536)
                        if not chunk:
                            raise OSError('GPS disconnected')
                        buffer += chunk
                        while b'\n' in buffer:
                            line, buffer = buffer.split(b'\n', 1)
                            receiver.feed(line.decode('ascii', errors='replace').strip(), time.monotonic())
                        if len(buffer) > 65536:
                            buffer = b''
                except (OSError, termios.error) as error:
                    logging.warning('%s', error)
                    close()
            else:
                time.sleep(0.2)
            now = time.monotonic()
            if now >= next_sample:
                writer.write(receiver.reading(now, fd is not None))
                next_sample = now + 1
    finally:
        close()


if __name__ == '__main__':
    main()
