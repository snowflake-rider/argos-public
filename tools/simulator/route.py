import json
import math
from pathlib import Path


def distance(a, b):
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlat, dlon = lat2 - lat1, math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_008.8 * 2 * math.asin(min(1, math.sqrt(h)))


def bearing(a, b):
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlon = math.radians(b[1] - a[1])
    return math.degrees(math.atan2(math.sin(dlon) * math.cos(lat2),
        math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon))) % 360


class Route:
    def __init__(self, path=None):
        self.scenario = json.loads(Path(path or Path(__file__).with_name("ilsan.json")).read_text())
        self.points = [(p["lat"], p["lon"]) for p in self.scenario["waypoints"]]
        if len(self.points) < 2 or any(not (-90 <= a <= 90 and -180 <= b <= 180) for a, b in self.points):
            raise ValueError("Route needs at least two valid coordinates")
        if self.points[-1] != self.points[0]:
            self.points.append(self.points[0])
        self.lengths = [distance(a, b) for a, b in zip(self.points, self.points[1:])]
        self.length = sum(self.lengths)
        if min(self.lengths) <= 0:
            raise ValueError("Consecutive route points must differ")

    def position(self, meters):
        remaining = max(0, min(meters, self.length))
        for a, b, length in zip(self.points, self.points[1:], self.lengths):
            if remaining <= length:
                fraction = remaining / length
                # Short synthetic connectors between the supplied pins, not road routing.
                return (a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)
            remaining -= length
        return self.points[-1]

    def sample(self, seconds, speed_kmh=18, loop=False):
        if not math.isfinite(seconds) or seconds < 0 or not math.isfinite(speed_kmh) or not 0 < speed_kmh <= 144:
            raise ValueError("Use nonnegative time and a speed from 0 to 144 km/h")
        meters = seconds * speed_kmh / 3.6
        if loop:
            meters %= self.length
        current = self.position(meters)
        ahead = self.position(min(meters + 1, self.length))
        return {"lat": current[0], "lon": current[1],
                "speed_kmh": speed_kmh if meters < self.length else 0,
                "course_deg": bearing(current, ahead) if current != ahead else 0}
