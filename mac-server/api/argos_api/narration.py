"""A ride's phone metrics, spoken by the private Mac voice service."""
import http.client
import json
import math
import os
import socket
import struct
import threading
import time
import unicodedata
from urllib.parse import urlsplit
from uuid import UUID


DEFAULT_TTS_URL = 'http://host.docker.internal:18769'
MAX_WAV_BYTES = 6_000_000
SAMPLE_RATE = 24_000
FIELDS = {'session_id', 'distance_m', 'moving_seconds', 'current_speed_kmh', 'max_speed_kmh'}
LIMITS = {'distance_m': 10_000_000, 'moving_seconds': 604_800,
          'current_speed_kmh': 162, 'max_speed_kmh': 162}


class SynthesisError(RuntimeError):
    """A safe client-facing error; never includes an upstream body or secret."""
    def __init__(self, message, status_code=502):
        super().__init__(message)
        self.status_code = status_code


def validate_payload(body):
    """Validate phone totals. Authentication/session ownership belongs to the route."""
    if not isinstance(body, dict) or set(body) != FIELDS:
        raise ValueError('Expected a session and its ride metrics.')
    session_id = body['session_id']
    try:
        canonical = isinstance(session_id, str) and str(UUID(session_id)) == session_id
    except ValueError:
        canonical = False
    if not canonical:
        raise ValueError('A canonical session UUID is required.')
    result = {'session_id': session_id}
    for name, high in LIMITS.items():
        value = body[name]
        if name == 'current_speed_kmh' and value is None:
            result[name] = None
            continue
        # Check bounds first: math.isfinite itself overflows on arbitrarily large ints.
        if (type(value) not in (int, float) or not 0 <= value <= high
                or not math.isfinite(value)):
            raise ValueError('Invalid ride metric: ' + name + '.')
        result[name] = float(value) if value else 0.0
    return result


def _decimal(value):
    return f'{value:.1f}'.rstrip('0').rstrip('.')


def line(body, status):
    """Friendly Korean facts only; null speed is unknown, never zero."""
    body = validate_payload(body)
    if status not in ('recording', 'paused'):
        raise ValueError('An active ride is required.')
    metres = int(body['distance_m'] + 0.5)
    distance = (f'{metres}미터' if metres < 1000
                else f'{_decimal(body["distance_m"] / 1000)}킬로미터')
    # Completed seconds avoid describing a not-yet-finished minute/hour as elapsed.
    hours, remaining = divmod(int(body['moving_seconds']), 3600)
    minutes, seconds = divmod(remaining, 60)
    duration = ' '.join(f'{n}{unit}' for n, unit in
                        ((hours, '시간'), (minutes, '분'), (seconds, '초')) if n) or '0초'
    ending = '야' if duration.endswith('초') else '이야'
    text = f'지금까지 {distance} 달렸어. 움직인 시간은 {duration}{ending}. '
    if status == 'paused':
        text += '지금은 주행을 잠깐 쉬는 중이야. '
    elif body['current_speed_kmh'] is None:
        text += '지금 속도는 아직 확인할 수 없어. '
    else:
        text += f'현재 속도는 시속 {_decimal(body["current_speed_kmh"])}킬로미터야. '
    return text + f'최고 속도는 시속 {_decimal(body["max_speed_kmh"])}킬로미터야.'


def _invalid_audio():
    return SynthesisError('Voice synthesis returned invalid audio.')


def _validate_wav(data):
    """Check RIFF/chunk lengths, one PCM stream and a bounded playable duration."""
    if (len(data) < 44 or len(data) > MAX_WAV_BYTES or data[:4] != b'RIFF'
            or data[8:12] != b'WAVE' or struct.unpack_from('<I', data, 4)[0] + 8 != len(data)):
        raise _invalid_audio()
    position, found_format, found_data = 12, False, False
    while position < len(data):
        if position + 8 > len(data):
            raise _invalid_audio()
        kind, size = struct.unpack_from('<4sI', data, position)
        start = position + 8
        position = start + size + (size % 2)
        if position > len(data):
            raise _invalid_audio()
        if kind == b'fmt ':
            if found_format or found_data or size not in (16, 18):
                raise _invalid_audio()
            if struct.unpack_from('<HHIIHH', data, start) != (1, 1, SAMPLE_RATE, 48_000, 2, 16):
                raise _invalid_audio()
            if size == 18 and data[start + 16:start + 18] != b'\x00\x00':
                raise _invalid_audio()
            found_format = True
        elif kind == b'data':
            if not found_format or found_data or size % 2 or not 9600 < size <= 5_760_000:
                raise _invalid_audio()
            found_data = True
    if not found_format or not found_data:
        raise _invalid_audio()
    return data


def _target(url, token):
    try:
        parts = urlsplit(url) if isinstance(url, str) else None
        valid = (parts is not None and parts.scheme in ('http', 'https') and parts.hostname
                 and parts.username is None and parts.password is None
                 and not parts.query and not parts.fragment and parts.port != 0
                 and all(33 <= ord(c) <= 126 for c in url))
    except (TypeError, ValueError):
        valid = False
    if (not valid or not isinstance(token, str) or not 1 <= len(token) <= 1024
            or any(not 33 <= ord(c) <= 126 for c in token)):
        raise SynthesisError('Voice synthesis is not configured.', 503)
    return parts


def synthesize(text, *, url=None, token=None, timeout=90.0):
    """POST only the spoken text and return a verified WAV; no redirects or proxies.

    A socket deadline also interrupts slow headers/body reads. DNS resolution is
    OS-managed; the default endpoint is Docker's local host alias.
    """
    if not isinstance(text, str):
        raise ValueError('Invalid narration text.')
    text = text.strip()
    if not 1 <= len(text) <= 400 or any(unicodedata.category(c).startswith('C') for c in text):
        raise ValueError('Invalid narration text.')
    if type(timeout) not in (int, float) or not 0 < timeout <= 90:
        raise ValueError('Invalid synthesis timeout.')
    url = os.environ.get('ARGOS_TTS_URL', DEFAULT_TTS_URL) if url is None else url
    token = os.environ.get('ARGOS_TTS_TOKEN', '') if token is None else token
    parts = _target(url, token)
    connection_class = http.client.HTTPSConnection if parts.scheme == 'https' else http.client.HTTPConnection
    connection = connection_class(parts.hostname, parts.port, timeout=timeout)
    deadline = time.monotonic() + timeout
    expired = threading.Event()
    timer = None
    try:
        connection.connect()
        transport = connection.sock

        def remaining():
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise TimeoutError()
            return seconds

        def expire():
            expired.set()
            try:
                transport.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        transport.settimeout(remaining())
        timer = threading.Timer(remaining(), expire)
        timer.daemon = True
        timer.start()
        connection.request('POST', parts.path.rstrip('/') + '/synthesize',
                           body=json.dumps({'text': text}, ensure_ascii=False).encode('utf-8'),
                           headers={'Content-Type': 'application/json', 'Accept': 'audio/wav',
                                    'Authorization': 'Bearer ' + token, 'Connection': 'close'})
        response = connection.getresponse()
        with response:
            if response.status in (429, 503):
                raise SynthesisError('Voice synthesis is busy. Try again shortly.', 503)
            if response.status == 504:
                raise SynthesisError('Voice synthesis timed out. Try again shortly.', 504)
            if response.status != 200:
                raise SynthesisError('Voice synthesis is unavailable.', 502)
            lengths = response.headers.get_all('Content-Length', [])
            if (len(lengths) > 1 or (lengths and (not lengths[0].isdigit() or len(lengths[0]) > 10))
                    or response.getheader('Content-Encoding', 'identity').lower() != 'identity'
                    or (lengths and response.getheader('Transfer-Encoding'))):
                raise _invalid_audio()
            length = int(lengths[0]) if lengths else None
            if length is not None and not 44 <= length <= MAX_WAV_BYTES:
                raise _invalid_audio()
            data = bytearray()
            while True:
                transport.settimeout(remaining())
                chunk = response.read1(min(65_536, MAX_WAV_BYTES + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > MAX_WAV_BYTES:
                    raise _invalid_audio()
                if response.isclosed():
                    break
            if expired.is_set():
                raise TimeoutError()
            if length is not None and length != len(data):
                raise _invalid_audio()
            return _validate_wav(bytes(data))
    except SynthesisError:
        if expired.is_set():
            raise SynthesisError('Voice synthesis timed out. Try again shortly.', 504) from None
        raise
    except TimeoutError:
        raise SynthesisError('Voice synthesis timed out. Try again shortly.', 504) from None
    except (OSError, http.client.HTTPException):
        if expired.is_set() or time.monotonic() >= deadline:
            raise SynthesisError('Voice synthesis timed out. Try again shortly.', 504) from None
        raise SynthesisError('Voice synthesis is unavailable.', 503) from None
    finally:
        if timer is not None:
            timer.cancel()
        connection.close()
