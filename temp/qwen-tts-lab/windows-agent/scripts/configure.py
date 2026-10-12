#!/usr/bin/env python3
"""Configure local secrets without putting credentials in shell history."""
import argparse
import os
from pathlib import Path
import secrets

from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--show-token", action="store_true", help="Display the local iPhone connection key")
    parser.add_argument("--non-interactive", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    path = ROOT / ".env"
    if not path.exists():
        path.write_text((ROOT / ".env.example").read_text())
    path.chmod(0o600)
    values = dotenv_values(path)
    if not values.get("VOICE_ACCESS_TOKEN"):
        set_key(path, "VOICE_ACCESS_TOKEN", secrets.token_urlsafe(32))
    if args.show_token:
        print(dotenv_values(path)["VOICE_ACCESS_TOKEN"])
        return
    print("Local .env is ready. Use --show-token when entering the connection key on your iPhone.")


if __name__ == "__main__":
    main()
