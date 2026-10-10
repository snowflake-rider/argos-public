#!/usr/bin/env python3
"""Build one named radar from canonical src/main.cpp; never flash automatically."""
import argparse
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
FQBN = "esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc,FlashSize=16M,PartitionScheme=default_8MB,PSRAM=disabled"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", choices=("pi0805_radar", "pi2304_radar"))
    parser.add_argument("--arduino-cli", default="arduino-cli")
    args = parser.parse_args()
    build = ROOT / ".build" / args.device
    sketch = build / "argos_radar"
    sketch.mkdir(parents=True, exist_ok=True)
    (sketch / "argos_radar.ino").write_text("// Implementation lives in main.cpp.\n")
    shutil.copyfile(ROOT / "src/main.cpp", sketch / "main.cpp")
    subprocess.run([args.arduino_cli, "compile", "--fqbn", FQBN,
                    "--build-property", f'compiler.cpp.extra_flags=-DBLE_NAME="{args.device}"',
                    "--build-path", str(build / "objects"),
                    "--output-dir", str(build / "output"), str(sketch)], check=True)
    print(build / "output")


if __name__ == "__main__":
    main()
