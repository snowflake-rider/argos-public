"""Run with nanopb==0.4.9.1 and grpcio-tools==1.84.0 installed."""
from pathlib import Path
import subprocess
import sys
import tempfile

import nanopb

root = Path(__file__).resolve().parents[1]
(root / "firmware/generated").mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as directory:
    descriptor = Path(directory) / "location.pb"
    subprocess.run([sys.executable, "-m", "grpc_tools.protoc", "-I", str(root / "proto"),
                    "--python_out=" + str(root / "argos_reverse"),
                    "--descriptor_set_out=" + str(descriptor),
                    str(root / "proto/location.proto")], check=True)
    generator = Path(nanopb.__file__).parent / "generator/nanopb_generator.py"
    subprocess.run([sys.executable, str(generator), "--error-on-unmatched",
                    "-f", str(root / "proto/location.options"),
                    "-D", str(root / "firmware/generated"), str(descriptor)], check=True)
