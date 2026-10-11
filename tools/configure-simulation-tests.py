#!/usr/bin/env python3
"""Copy Xcode's test run beside the original and inject the simulator connection."""
import argparse
import os
import plistlib
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("xctestrun", type=Path)
parser.add_argument("--url", default="http://127.0.0.1:18766")
args = parser.parse_args()
data = plistlib.loads(args.xctestrun.read_bytes())
if "TestConfigurations" in data:
    targets = [t for c in data["TestConfigurations"] for t in c["TestTargets"]]
else:
    targets = [v for k, v in data.items() if not k.startswith("__")]
for target in targets:
    target.setdefault("EnvironmentVariables", {}).update({
        "ARGOS_SIMULATOR_URL": args.url,
        "ARGOS_SIM_TOKEN": os.environ.get("ARGOS_SIM_TOKEN", "argos-simulation-only")})
output = args.xctestrun.with_name(args.xctestrun.stem + "-Simulation.xctestrun")
output.write_bytes(plistlib.dumps(data))
print(output)
