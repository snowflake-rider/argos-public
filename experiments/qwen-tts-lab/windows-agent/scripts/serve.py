#!/usr/bin/env python3
"""Foreground service; Ctrl-C stops the processes started by this launcher."""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.parse import urlparse

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_agent.config import load_settings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--http-local", action="store_true", help="HTTP on 127.0.0.1:8443 for desktop testing or an existing HTTPS proxy")
    args = parser.parse_args()
    os.chdir(ROOT)
    os.umask(0o077)
    cfg = load_settings()
    missing = cfg.missing_local()
    if missing:
        raise SystemExit("\n".join(missing))
    tls = ROOT / "var/tls"
    if not args.http_local and not all((tls / item).is_file() for item in ("server.pem", "server.key")):
        raise SystemExit("Create HTTPS certificates first: .venv/bin/python scripts/create-cert.py --host WINDOWS_LAN_IP")
    url = urlparse(cfg.ollama_url)
    if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost") or url.port != 11435:
        raise SystemExit("The managed launcher requires OLLAMA_URL=http://127.0.0.1:11435 (dedicated local instance).")
    binary = ROOT / ".runtime/ollama/bin/ollama"
    if not binary.is_file():
        raise SystemExit("Run bash scripts/setup.sh first: local Ollama binary is missing.")
    cache = Path.home() / ".cache/qwen-voice/ollama"
    cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, OLLAMA_HOST="127.0.0.1:11435", OLLAMA_MODELS=str(cache),
               OLLAMA_CONTEXT_LENGTH="8192", OLLAMA_NUM_PARALLEL="1",
               OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_KEEP_ALIVE="0")
    # Never adopt or stop an unrelated listener on our dedicated port.
    try:
        httpx.get(cfg.ollama_url + "/api/version", timeout=2).raise_for_status()
    except httpx.HTTPError:
        pass
    else:
        raise SystemExit("Port 11435 is already in use. Stop the previous voice server before starting another.")
    process = subprocess.Popen([str(binary), "serve"], env=env, start_new_session=True)
    try:
        for attempt in range(60):
            if process.poll() is not None:
                raise RuntimeError("Ollama exited; inspect the terminal output.")
            try:
                response = httpx.get(cfg.ollama_url + "/api/version", timeout=1)
                response.raise_for_status()
                break
            except httpx.HTTPError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Ollama did not become ready.")
        subprocess.run([str(binary), "pull", cfg.ollama_model], env=env, check=True)
        port = int(os.getenv("VOICE_PORT", "8443"))
        options = {} if args.http_local else {"ssl_certfile": str(tls / "server.pem"), "ssl_keyfile": str(tls / "server.key")}
        uvicorn.run("voice_agent.app:create_app", factory=True, host="127.0.0.1" if args.http_local else "0.0.0.0",
                    port=port, workers=1, access_log=False, **options)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


if __name__ == "__main__":
    main()
