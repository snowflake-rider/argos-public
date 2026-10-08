"""GPSD adapter. Uses Debian's official python3-gps binding when selected."""
import logging
import math
import signal
import socket
import time
from datetime import datetime, timezone

from logger import Receiver, Writer


def finite(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


class GpsdReceiver:
    def __init__(self, device):
        self.device = device
        self.raw = Receiver()
        self.tpv = None
        self.sky = None
        self.active = False

    def feed(self, report, now):
        kind = report.get('class')
        if kind == 'DEVICES':
            devices = report.get('devices', [])
            self.active = any(d.get('path') == self.device and d.get('activated')
                              for d in devices)
            if not self.active:
                self.tpv = self.sky = None
                self.raw = Receiver()
            return
        if report.get('device', report.get('path')) != self.device:
            return
        if kind == 'DEVICE':
            if report.get('activated') is None:
                return  # Configuration-only notifications do not mean removal.
            self.active = bool(report.get('activated'))
            if not self.active:
                self.tpv = self.sky = None
                self.raw = Receiver()
        elif kind in ('TPV', 'SKY'):
            self.active = True
            # Reports replace rather than refresh old fields that were omitted.
            if kind == 'TPV':
                self.tpv = (now, report)
            else:
                self.sky = (now, report)

    def reading(self, now, connected):
        connected = connected and self.active
        row = self.raw.reading(now, connected)
        # Raw NMEA supplies diagnostics only; GPSD owns position validity.
        for key in ('latitude', 'longitude', 'altitude_m', 'speed_kmh', 'course_deg'):
            row[key] = None
        row.update(fix_valid=False, backend='gpsd', gpsd_fresh=False,
                   gpsd_mode=None, gpsd_status=None)
        if self.sky and connected and now - self.sky[0] < 3:
            sky = self.sky[1]
            if row['satellites_used'] is None and finite(sky.get('uSat')):
                row['satellites_used'] = int(sky['uSat'])
            if row['hdop'] is None and finite(sky.get('hdop')):
                row['hdop'] = sky['hdop']
        if not self.tpv or not connected or now - self.tpv[0] >= 3:
            return row
        tpv = self.tpv[1]
        row.update(gpsd_fresh=True, gpsd_mode=tpv.get('mode'), gpsd_status=tpv.get('status'))
        # Existing API requires nmea_fresh. This backend deliberately requires
        # raw NMEA as well as fresh TPV; binary-only receivers are not qualified.
        lat, lon = tpv.get('lat'), tpv.get('lon')
        valid = (row['nmea_fresh'] and tpv.get('mode') in (2, 3)
                 and finite(lat) and finite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180)
        if not valid:
            return row
        row.update(fix_valid=True, latitude=lat, longitude=lon)
        if tpv.get('mode') == 3 and finite(tpv.get('altMSL')):
            row['altitude_m'] = tpv['altMSL']
        if finite(tpv.get('speed')) and tpv['speed'] >= 0:
            row['speed_kmh'] = round(tpv['speed'] * 3.6, 3)
        if finite(tpv.get('track')):
            row['course_deg'] = tpv['track']
        # Never copy GPSD mode/status into NMEA GGA fix_quality: their enums differ.
        # Require the GGA epoch to match before retaining its quality indicator.
        row['fix_quality'] = None
        try:
            dt = datetime.fromisoformat(tpv['time'].replace('Z', '+00:00')).astimezone(timezone.utc)
            gps_time = dt.strftime('%H%M%S') + f'.{dt.microsecond:06d}'
            if row['gps_time_utc'] and row['gps_time_utc'][:6] == gps_time[:6]:
                gga = self.raw.messages.get('GGA')
                if gga and now - gga[0] < 3 and gga[1][6].isdigit():
                    row['fix_quality'] = int(gga[1][6])
            row.update(gps_time_utc=gps_time, gps_date_ddmmyy=dt.strftime('%d%m%y'))
        except (KeyError, TypeError, ValueError, OverflowError):
            row.update(gps_time_utc=None, gps_date_ddmmyy=None)
        return row


def run(args):
    try:
        import gps
    except ImportError as error:
        raise SystemExit('GPSD backend requires the official python3-gps package (or run-gpsd-logger).') from error
    writer = Writer(args.output)
    receiver = GpsdReceiver(args.device)
    session = None
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    next_open, next_sample = 0, time.monotonic()
    try:
        while running:
            now = time.monotonic()
            if session is None and now >= next_open:
                next_open = now + 5
                try:
                    session = gps.gps(host='127.0.0.1', port=str(args.gpsd_port))
                    session.sock.settimeout(0.25)
                    session.stream(gps.WATCH_ENABLE | gps.WATCH_JSON | gps.WATCH_RARE
                                   | gps.WATCH_DEVICE, args.device)
                    logging.info('GPSD connected on localhost:%s, device %s', args.gpsd_port, args.device)
                except OSError as error:
                    if session is not None:
                        session.close()
                    session = None
                    logging.warning('Waiting for GPSD: %s', error)
            if session is not None:
                try:
                    if session.waiting(max(0, min(0.25, next_sample - now))):
                        if session.read() < 0:
                            raise OSError('GPSD disconnected')
                        now = time.monotonic()
                        if session.response.startswith('{'):
                            if session.data.get('class') == 'ERROR':
                                raise OSError(session.data.get('message', 'GPSD error'))
                            receiver.feed(session.data, now)
                        elif session.response.startswith('$'):
                            receiver.raw.feed(session.response.strip(), now)
                except socket.timeout:
                    pass  # A fragmented line must not stall the one-second writer.
                except (OSError, gps.client.json_error, ValueError) as error:
                    logging.warning('GPSD read failed: %s', error)
                    session.close()
                    session = None
                    receiver = GpsdReceiver(args.device)
            else:
                time.sleep(0.2)
            now = time.monotonic()
            if now >= next_sample:
                writer.write(receiver.reading(now, session is not None))
                next_sample = now + 1
    finally:
        if session is not None:
            session.close()
