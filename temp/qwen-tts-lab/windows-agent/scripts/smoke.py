#!/usr/bin/env python3
"""Run the real workflow; supplied GPS goes to Photon and area names to web search."""
import argparse
import json
from pathlib import Path
import ssl
import sys
import time
from urllib.parse import urljoin, urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_agent.config import load_settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://127.0.0.1:8443")
    parser.add_argument("--latitude", type=float, required=True)
    parser.add_argument("--longitude", type=float, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text")
    group.add_argument("--audio", type=Path)
    args = parser.parse_args()
    cfg = load_settings()
    # This diagnostic is intentionally local; never send the access token to an arbitrary host.
    parsed = urlparse(args.url)
    if parsed.hostname not in ("127.0.0.1", "localhost") or parsed.scheme not in ("http", "https"):
        parser.error("Use a localhost URL; run this script on the Windows/WSL server")
    verify = ssl.create_default_context(cafile=str(ROOT / "var/tls/ca.pem")) if parsed.scheme == "https" else True
    headers = {"Authorization": "Bearer " + cfg.access_token}
    coords = {"latitude": args.latitude, "longitude": args.longitude, "accuracy_m": 0}
    with httpx.Client(base_url=args.url, headers=headers, verify=verify, timeout=60) as client:
        if args.audio:
            with args.audio.open("rb") as handle:
                response = client.post("/api/queries", data=coords,
                                       files={"audio": (args.audio.name, handle, "application/octet-stream")})
        else:
            response = client.post("/api/text-queries", json={**coords, "text": args.text})
        if response.is_error:
            raise SystemExit(response.text)
        identifier = response.json()["id"]
        deadline = time.monotonic() + 1200
        previous = None
        while time.monotonic() < deadline:
            response = client.get(f"/api/queries/{identifier}")
            response.raise_for_status()
            job = response.json()
            if job["status"] != previous:
                print(job["status"], flush=True)
                previous = job["status"]
            if job["status"] == "failed":
                raise SystemExit(job["error"])
            if job["status"] == "completed":
                audio_url = urljoin(args.url, job["audio_url"])
                if urlparse(audio_url).netloc != parsed.netloc:
                    raise SystemExit("Unexpected audio origin")
                audio = client.get(audio_url)
                audio.raise_for_status()
                destination = ROOT / "var/smoke-answer.wav"
                destination.parent.mkdir(exist_ok=True, mode=0o700)
                destination.write_bytes(audio.content)
                (ROOT / "var/smoke-result.json").write_text(json.dumps(job, ensure_ascii=False, indent=2))
                print(f"Completed: {destination}")
                print(json.dumps(job["timings"], ensure_ascii=False))
                return
            time.sleep(1)
        raise SystemExit("Timed out waiting for the real workflow")


if __name__ == "__main__":
    main()
