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
        feature = json.loads(Path(path or Path(__file__).with_name("ilsan.geojson")).read_text())
        if feature["type"] != "Feature" or feature["geometry"]["type"] != "LineString":
            raise ValueError("Route must be a GeoJSON LineString feature")
        self.scenario = feature["properties"]
        self.points = [(lat, lon) for lon, lat in feature["geometry"]["coordinates"]]
        if len(self.points) < 2 or any(not (-90 <= a <= 90 and -180 <= b <= 180) for a, b in self.points):
            raise ValueError("Route needs at least two valid coordinates")
        self.closed = self.points[-1] == self.points[0]
        self.lengths = [distance(a, b) for a, b in zip(self.points, self.points[1:])]
        self.length = sum(self.lengths)
        if min(self.lengths) <= 0:
            raise ValueError("Consecutive route points must differ")

    def position(self, meters):
        remaining = max(0, min(meters, self.length))
        for a, b, length in zip(self.points, self.points[1:], self.lengths):
            if remaining <= length:
                fraction = remaining / length
                # Interpolate only along the cached, full-resolution bike route.
                return (a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)
            remaining -= length
        return self.points[-1]

    def traveled_position(self, meters, loop=False):
        if loop:
            if self.closed:
                meters %= self.length
            else:
                # An open route repeats out and back; never join its endpoints.
                meters %= 2 * self.length
                if meters > self.length:
                    meters = 2 * self.length - meters
        return self.position(meters)

    def sample(self, seconds, speed_kmh=18, loop=False):
        if not math.isfinite(seconds) or seconds < 0 or not math.isfinite(speed_kmh) or not 0 < speed_kmh <= 144:
            raise ValueError("Use nonnegative time and a speed from 0 to 144 km/h")
        meters = seconds * speed_kmh / 3.6
        current = self.traveled_position(meters, loop)
        ahead = self.traveled_position(meters + 1, loop)
        return {"lat": current[0], "lon": current[1],
                "speed_kmh": speed_kmh if loop or meters < self.length else 0,
                "course_deg": bearing(current, ahead) if current != ahead else 0}
