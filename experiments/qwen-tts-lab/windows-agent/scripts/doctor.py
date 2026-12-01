#!/usr/bin/env python3
"""Read-only host diagnostics. No restart, downloads, or secret output."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_agent.config import load_settings
from voice_agent.pipeline import Pipeline


def main():
    cfg = load_settings()
    checks = []
    for name in ("asr", "tts"):
        python = ROOT / f".venv-{name}/bin/python"
        if not python.exists():
            checks.append({"worker": name, "ok": False, "error": "Run scripts/setup.sh"})
            continue
        try:
            result = subprocess.run([str(python), str(ROOT / f"workers/{name}.py"), "--check"],
                                    capture_output=True, text=True, timeout=90)
            if result.returncode:
                # Worker check imports and probes CUDA only; no credentials or voice input.
                checks.append({"worker": name, "ok": False, "error": result.stderr[-3000:]})
            else:
                checks.append(json.loads(result.stdout))
        except (subprocess.TimeoutExpired, ValueError) as exc:
            checks.append({"worker": name, "ok": False, "error": type(exc).__name__})
    missing = asyncio.run(Pipeline(cfg).readiness())
    report = {"ready": not missing and all(item.get("ok") for item in checks),
              "missing": missing, "workers": checks,
              "reference_exists": cfg.reference.is_file(),
              "search_provider": "web (no API key)",
              "https_certificate_exists": (ROOT / "var/tls/server.pem").is_file()}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
