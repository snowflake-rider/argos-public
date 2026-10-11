"""Decode the newline-delimited NUS protocol from the supplied LD2451 firmware."""

MAX_LINE = 512
MAX_TARGETS = 10


def number(value, minimum, maximum):
    if not value or value.strip() != value or not value.lstrip("-").isascii() or not value.lstrip("-").isdigit():
        raise ValueError("expected decimal integer")
    result = int(value)
    if not minimum <= result <= maximum:
        raise ValueError("value outside protocol range")
    return result


def parse_frame(line):
    fields = line.decode("ascii").rstrip("\r").split(",")
    if len(fields) < 2:
        raise ValueError("incomplete frame")
    kind = fields[0]
    sequence = number(fields[1], 0, 0xFFFFFFFF)
    if kind == "N" and len(fields) == 2:
        return {"sequence": sequence, "radar_present": False, "alarm": None, "targets": []}
    if kind != "T" or len(fields) < 4:
        raise ValueError("unknown or incomplete frame")
    count = number(fields[2], 0, MAX_TARGETS)
    alarm = number(fields[3], 0, 255)
    if len(fields) != 4 + count * 5:
        raise ValueError("target count does not match payload")
    targets = []
    for i in range(count):
        angle, distance, direction, speed, snr = fields[4 + i * 5:9 + i * 5]
        targets.append({
            "angle_deg": number(angle, -128, 127),
            "distance_m": number(distance, 0, 255),
            "direction": number(direction, 0, 1),
            "speed_kmh": number(speed, 0, 255),
            "snr": number(snr, 0, 255),
        })
    return {"sequence": sequence, "radar_present": True, "alarm": alarm, "targets": targets}


class Decoder:
    """Accept fragmented/coalesced notifications, discarding oversized lines fully."""

    def __init__(self):
        self.buffer = bytearray()
        self.discarding = False
        self.errors = 0

    def feed(self, data):
        frames = []
        for byte in data:
            if byte == 10:
                if not self.discarding and self.buffer:
                    try:
                        frames.append(parse_frame(bytes(self.buffer)))
                    except (ValueError, UnicodeError):
                        self.errors += 1
                self.buffer.clear()
                self.discarding = False
            elif not self.discarding:
                self.buffer.append(byte)
                if len(self.buffer) > MAX_LINE:
                    self.errors += 1
                    self.buffer.clear()
                    self.discarding = True
        return frames


def assess(targets):
    """Prototype thresholds matching the supplied tools/radar_log.py."""
    level = 0
    evaluated = []
    for target in targets:
        ttc = None
        severity = 0
        if target["direction"] == 1 and target["speed_kmh"] > 0:
            ttc = target["distance_m"] / (target["speed_kmh"] / 3.6)
            if target["distance_m"] <= 10 or ttc <= 2:
                severity = 3
            elif target["distance_m"] <= 30 or ttc <= 4:
                severity = 2
            else:
                severity = 1
        level = max(level, severity)
        evaluated.append({**target, "ttc_seconds": round(ttc, 3) if ttc is not None else None})
    return ("SAFE", "CAUTION", "WARNING", "DANGER")[level], evaluated
