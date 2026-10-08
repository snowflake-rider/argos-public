"""Test the dry-run application, no-file-write behavior and protobuf interoperability.

Run with build/nanopb-tools/venv/bin/python after tools/generate-protobuf.sh.
No GPS device or project database is accessed; SQLite is not linked.
"""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="argos-stream-integration-") as temporary:
        temp = Path(temporary)
        subprocess.run([
            sys.executable, "-m", "grpc_tools.protoc", "-I", str(ROOT / "proto"),
            "--python_out=" + str(temp), str(ROOT / "proto/gps.proto")
        ], check=True)
        spec = importlib.util.spec_from_file_location("gps_pb2", temp / "gps_pb2.py")
        proto = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(proto)

        common = ["src/gps_protobuf.c", "src/gps_stream.c", "src/gps_session.c",
                  "src/generated/gps.pb.c", "third_party/nanopb/pb_common.c",
                  "third_party/nanopb/pb_encode.c", "third_party/nanopb/pb_decode.c"]
        binary = temp / "streamer"
        codec = temp / "codec-test"
        for output, sources in [(binary, ["src/main.c", "tests/gps_reader_stub.c"]),
                                (codec, ["tests/test_gps_protobuf.c"])]:
            subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Isrc",
                "-Ithird_party/nanopb", *common, *sources, "-o", str(output)
            ], cwd=ROOT, check=True)

        for count, fail_read, backend in [(1200, False, []), (63, False, []),
                                          (0, True, []), (63, False, ["--backend", "nmea"])]:
            run_dir = temp / f"run-{count}-{len(backend)}"
            run_dir.mkdir()
            # Verify existing files are untouched, and empty directories stay empty.
            expected_files = {}
            if count == 1200:
                expected_files = {name: b"existing data - leave untouched"
                                  for name in ("gps.db", "gps.pb", "gps.json")}
                for name, content in expected_files.items():
                    (run_dir / name).write_bytes(content)
            env = {**os.environ, "GPS_TEST_READ_COUNT": str(count)}
            env.pop("GPS_TEST_READ_FAIL", None)
            if fail_read:
                env["GPS_TEST_READ_FAIL"] = "1"
            result = subprocess.run([str(binary), "--dry-run", "7", *backend], cwd=run_dir,
                                    env=env, capture_output=True, text=True, timeout=10)
            assert result.returncode == int(fail_read), result.stderr
            assert result.stdout == ""
            assert f"{count} points encoded, 0 transmitted" in result.stderr
            assert result.stderr.count("not transmitted.") == count
            actual_files = {p.name: p.read_bytes() for p in run_dir.iterdir()}
            assert actual_files == expected_files

        for args in [[], ["7"], ["--dry-run", "-1"], ["--dry-run", "abc"]]:
            result = subprocess.run([str(binary), *args], cwd=temp, capture_output=True,
                                    text=True, timeout=10)
            assert result.returncode == 1
        result = subprocess.run([str(binary)], cwd=temp, capture_output=True, text=True)
        assert "Server transport is not configured yet" in result.stderr

        wire = subprocess.run([str(codec), "--emit"], cwd=temp, check=True,
                              capture_output=True, timeout=10).stdout
        batch = proto.GpsBatch()
        batch.ParseFromString(wire)
        assert batch.IsInitialized() and batch.schema_version == 1 and batch.user_id == 7
        assert len(batch.session_id) == 36 and len(batch.points) == 1
        point = batch.points[0]
        assert point.HasField("position") and point.position.latitude_deg == 37.5
        assert point.position.longitude_deg == 127 and point.altitude_m == 15.5
        assert point.datetime_utc.year == 2024 and point.datetime_utc.month == 2
        assert point.datetime_utc.day == 29 and point.datetime_utc.second == 56.125
        assert point.speed_kmh == 12.25 and point.hdop == 0.9
        print("Dry-run, no-file-write and protobuf interoperability tests passed.")


if __name__ == "__main__":
    main()
