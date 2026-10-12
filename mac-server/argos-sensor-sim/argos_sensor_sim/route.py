"""The road the simulated riders follow: a recorded bicycle route through Ilsan Lake Park.

`ilsan.geojson` holds the 76 points an OSRM bike router returned for the 1.19 km
path. Nothing is routed at run time; positions are interpolated along those points.
"""
import json
import math
from pathlib import Path


def distance(a, b):
    """Meters between two (latitude, longitude) points."""
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlat, dlon = lat2 - lat1, math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_008.8 * 2 * math.asin(min(1, math.sqrt(h)))


def bearing(a, b):
    """Compass direction from a to b, 0..360 degrees."""
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlon = math.radians(b[1] - a[1])
    return math.degrees(math.atan2(math.sin(dlon) * math.cos(lat2),
        math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon))) % 360


class Route:
    def __init__(self, path=Path(__file__).with_name("ilsan.geojson")):
        feature = json.loads(Path(path).read_text())
        self.name = feature["properties"]["name"]
        self.points = [(lat, lon) for lon, lat in feature["geometry"]["coordinates"]]
        self.lengths = [distance(a, b) for a, b in zip(self.points, self.points[1:])]
        self.length = sum(self.lengths)

    def at(self, meters, loop=True):
        """The point `meters` along the route.

        The route is open, so a looping rider turns round at the end and rides it
        back; the two ends are never joined by a straight line. Without `loop` the
        rider stays at the last point.
        """
        if loop:
            meters %= 2 * self.length
            if meters > self.length:
                meters = 2 * self.length - meters
        remaining = max(0, min(meters, self.length))
        for a, b, length in zip(self.points, self.points[1:], self.lengths):
            if remaining <= length:
                fraction = remaining / length
                return (a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)
            remaining -= length
        return self.points[-1]


ROUTE = Route()
