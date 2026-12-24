"""Replay the synthetic Ilsan fixture through the Mac matcher without any writes."""
import argparse
import json
from statistics import mean
import sys

from argos_ingest import matcher


def replay(fixture, missing, base_url):
    if fixture.get("synthetic") is not True:
        raise ValueError("Expected a synthetic fixture")
    fixes = [dict(p, row=p["index"] + 1, device="pi0805", session=fixture["session"],
                  ride="synthetic", resumed_at=None)
             for p in fixture["points"] if p["index"] not in missing]
    pairs = []
    endpoints = {}
    for a, b in zip(fixes, fixes[1:]):
        status, confidence, points = matcher.resolve_pair(a, b, base_url)
        if status is None:
            raise RuntimeError(f"No usable response from the local OSRM engine at {base_url}")
        geometry = None
        if points:
            coords = [[lon, lat] for _, lat, lon in points]
            geometry = dict(type="LineString", coordinates=coords)
            # At a shared sample time use the start of the later accepted pair.
            endpoints[a["row"]], endpoints[b["row"]] = coords[0], coords[-1]
        pairs.append(dict(after_row=a["row"], before_row=b["row"], elapsed_ms=b["ts_ms"]-a["ts_ms"],
                          skipped_source_rows=b["row"]-a["row"]-1, status=status,
                          confidence=confidence, geometry=geometry))

    raw_errors, replay_errors = [], []
    for p in fixes:
        lon, lat = p["reference"]
        raw = [p["longitude"], p["latitude"]]
        x, y = endpoints.get(p["row"], raw)
        raw_errors.append(matcher.distance(lat, lon, raw[1], raw[0]))
        replay_errors.append(matcher.distance(lat, lon, y, x))
    return dict(missing=missing, pairs=pairs, covered=len(endpoints),
                mean_raw_m=mean(raw_errors), mean_replay_m=mean(replay_errors),
                max_replay_m=max(replay_errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=15000)
    port = parser.parse_args().port
    if not 0 < port <= 65535:
        parser.error("Invalid OSRM port")
    fixture = json.load(sys.stdin)
    scenarios = {"complete": [], "gapped": fixture["dropped_indices"], "outage": list(range(40, 55))}
    results = {name: replay(fixture, missing, f"http://127.0.0.1:{port}")
               for name, missing in scenarios.items()}
    json.dump(results, sys.stdout, allow_nan=False)
