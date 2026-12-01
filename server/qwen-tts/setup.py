#!/usr/bin/env python3
"""Install the Mac Qwen service using the existing environment and cached weights."""

import argparse
import os
from pathlib import Path
import plistlib
import secrets
import subprocess
import sys

from backend import check_reference
from server import read_env, validate_token

SOURCE = Path(__file__).resolve().parent
WORKSPACE = SOURCE.parents[1]
CONFIG = Path.home() / ".config/argos/qwen-tts"
DEPLOYED = Path.home() / ".local/share/argos/qwen-tts-service"
PYTHON = Path.home() / ".local/share/argos-qwen-tts/.venv/bin/python"
PLIST = Path.home() / "Library/LaunchAgents/com.argos.qwen-tts.plist"
LOG = Path.home() / "Library/Logs/Argos/qwen-tts.log"
LABEL = "com.argos.qwen-tts"


def private_write(path: Path, content: bytes):
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            output.write(content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate prerequisites without installing")
    args = parser.parse_args()
    try:
        if sys.platform != "darwin":
            raise RuntimeError("Install on the Apple Silicon Mac, not in an API container.")
        if not PYTHON.exists():
            raise RuntimeError("The existing argos-qwen-tts Python environment is missing.")
        runtime_check = subprocess.run(
            [str(PYTHON), "-c", "from backend import check_runtime, MODEL, REVISION; "
             "from huggingface_hub import snapshot_download; "
             "check_runtime(); snapshot_download(MODEL, revision=REVISION, local_files_only=True)"],
            cwd=SOURCE, stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
        )
        if runtime_check.returncode:
            raise RuntimeError("Pinned MLX packages or cached Qwen weights are missing; restore the proven lab environment first.")
        audio = WORKSPACE / "experiments/qwen-tts-lab/windows-agent/assets/reference-19-35.wav"
        transcript = audio.with_suffix(".txt")
        # Once installed, the service does not depend on temp/ or Downloads/.
        if not audio.exists() and (CONFIG / "reference.wav").exists():
            audio, transcript = CONFIG / "reference.wav", CONFIG / "reference.txt"
        check_reference(audio, transcript)
        if args.check:
            print("Qwen prerequisites verified; no files or services changed.")
            return 0

        target = f"gui/{os.getuid()}/{LABEL}"
        loaded = subprocess.run(["/bin/launchctl", "print", target], capture_output=True, timeout=5)
        if loaded.returncode == 0:
            raise RuntimeError("Stop qwenttsctl before updating the installed service.")
        if loaded.returncode != 113:
            raise RuntimeError("Could not inspect LaunchAgent state in this Mac login session.")
        CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
        CONFIG.chmod(0o700)
        DEPLOYED.mkdir(parents=True, exist_ok=True, mode=0o700)
        DEPLOYED.chmod(0o700)
        existing = read_env(CONFIG / "service.env")
        token = validate_token(existing.get("ARGOS_TTS_TOKEN") or secrets.token_urlsafe(32))
        port = int(existing.get("ARGOS_TTS_PORT", "18769"))
        if not 1 <= port <= 65535:
            raise ValueError("Invalid installed Qwen service port.")
        private_write(CONFIG / "service.env", f"ARGOS_TTS_TOKEN={token}\nARGOS_TTS_PORT={port}\n".encode())
        private_write(CONFIG / "reference.wav", audio.read_bytes())
        private_write(CONFIG / "reference.txt", transcript.read_bytes())
        for filename in ("backend.py", "server.py"):
            private_write(DEPLOYED / filename, (SOURCE / filename).read_bytes())
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a"):
            pass
        LOG.chmod(0o600)
        definition = {
            "Label": LABEL,
            "ProgramArguments": [str(PYTHON), "-u", str(DEPLOYED / "server.py"), "--env-file", str(CONFIG / "service.env")],
            "WorkingDirectory": str(DEPLOYED),
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
            "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG),
            "EnvironmentVariables": {"TOKENIZERS_PARALLELISM": "false"},
        }
        private_write(PLIST, plistlib.dumps(definition))
        subprocess.run(["/bin/launchctl", "disable", target], check=True, capture_output=True, timeout=5)
        print(f"Installed stopped Qwen service; private token is in {CONFIG / 'service.env'}.")
        print(f"Start when ready: {SOURCE / 'qwenttsctl'} start")
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Qwen installation failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
