"""Install this user's configured STM32 bridge as a launchd service."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys


def main():
    private = Path.home() / ".config/argos/stm32"
    if not (private / "bridge.json").is_file():
        raise SystemExit("Provision ~/.config/argos/stm32/bridge.json first; see README.md.")
    root = Path(__file__).resolve().parent
    label = "com.argos.stm32-bridge"
    service = f"gui/{os.getuid()}/{label}"
    agent = Path.home() / "Library/LaunchAgents" / (label + ".plist")
    agent.parent.mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": label,
        "ProgramArguments": [sys.executable, "-u", str(root / "bridge.py"), "--config", str(private / "bridge.json")],
        "WorkingDirectory": str(root), "RunAtLoad": True, "KeepAlive": True,
        "ThrottleInterval": 10, "Umask": 0o077,
        "StandardOutPath": str(private / "bridge.log"),
        "StandardErrorPath": str(private / "bridge.log"),
    }
    if subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0:
        subprocess.run(["launchctl", "bootout", service], check=True)
    agent.write_bytes(plistlib.dumps(plist))
    subprocess.run(["plutil", "-lint", str(agent)], check=True)
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(agent)], check=True)
    print("Installed " + label)


if __name__ == "__main__":
    main()
