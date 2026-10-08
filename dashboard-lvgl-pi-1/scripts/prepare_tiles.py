#!/usr/bin/env python3
"""Fetch only the demo's current viewport; keep an HTTP cache for >=7 days."""
import argparse
import array
import io
import json
import math
import os
from pathlib import Path
import struct
import sys
import time
import urllib.error
import urllib.request

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
HEADER = struct.pack("<BBHHHHH", 0x19, 0x12, 0, 256, 256, 512, 0)


def viewport(config):
    n = 2 ** config["zoom"]
    x = (config["center_lon"] + 180) / 360 * n * 256
    lat = math.radians(config["center_lat"])
    y = (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * n * 256
    left, top = x - config["map_width"] / 2, y - config["map_height"] / 2
    for ty in range(math.floor(top / 256), math.ceil((top + config["map_height"]) / 256)):
        for tx in range(math.floor(left / 256), math.ceil((left + config["map_width"]) / 256)):
            yield config["zoom"], tx, ty


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(data)
    temp.replace(path)


def convert(raw):
    with Image.open(io.BytesIO(raw)) as image:
        if image.size != (256, 256):
            raise ValueError(f"Unexpected tile dimensions: {image.size}")
        rgb = image.convert("RGB")
        pixels = array.array("H", (((r & 248) << 8) | ((g & 252) << 3) | (b >> 3)
                                  for r, g, b in rgb.getdata()))
    if sys.byteorder != "little":
        pixels.byteswap()
    return HEADER + pixels.tobytes()


def prepare(config, data, check):
    tiles = list(viewport(config))
    for z, x, y in tiles:
        target = data / "street" / str(z) / str(x) / f"{y}.bin"
        if check:
            payload = target.read_bytes()
            if len(payload) != 131084 or payload[:12] != HEADER:
                raise ValueError(f"Invalid RGB565 tile: {target}")
            continue
        png = data / "http-cache" / str(z) / str(x) / f"{y}.png"
        metadata = png.with_suffix(".json")
        if not png.exists() or time.time() - png.stat().st_mtime >= 7 * 86400:
            headers = {"User-Agent": config["user_agent"]}
            if metadata.exists():
                saved = json.loads(metadata.read_text())
                if saved.get("etag"):
                    headers["If-None-Match"] = saved["etag"]
                if saved.get("last_modified"):
                    headers["If-Modified-Since"] = saved["last_modified"]
            url = config["tile_url"].format(z=z, x=x, y=y)
            request = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    raw = response.read(2 * 1024 * 1024)
                    convert(raw)  # Validate before replacing a good cached response.
                    atomic_write(png, raw)
                    atomic_write(metadata, json.dumps({
                        "url": url, "etag": response.headers.get("ETag"),
                        "last_modified": response.headers.get("Last-Modified")
                    }).encode())
            except urllib.error.HTTPError as error:
                if error.code == 304 and png.exists():
                    os.utime(png, None)
                else:
                    raise
            time.sleep(0.15)
        atomic_write(target, convert(png.read_bytes()))
        print(f"Ready {z}/{x}/{y}", flush=True)
    print(f"{'Validated' if check else 'Prepared'} {len(tiles)} visible RGB565 tiles.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate local tiles without network access")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    try:
        prepare(json.loads((ROOT / "map.json").read_text()), args.data, args.check)
    except (OSError, ValueError) as error:
        sys.exit(f"Tile preparation failed: {error}")
