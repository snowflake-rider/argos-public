#!/usr/bin/env python3
"""Install the pinned ARM64 relay on the Pi. Run with sudo; prints no secrets."""
import base64
import grp
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import pwd
import secrets
import subprocess
import tarfile
import tempfile
import urllib.request

VERSION = "1.21.2"
SHA256 = "180a235374a548d9133cdd5e20f5dbd8b01317be1c86e0d7e66df585dc42ed6f"
URL = f"https://github.com/bluenviron/mediamtx/releases/download/v{VERSION}/mediamtx_v{VERSION}_linux_arm64.tar.gz"
HERE = Path(__file__).resolve().parent


def run(*args):
    subprocess.run(args, check=True)


def write_file(path, data, mode, gid=0):
    """Write root-owned files atomically; credentials never have permissive modes."""
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            os.fchmod(file.fileno(), mode)
            os.fchown(file.fileno(), 0, gid)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def main():
    if os.geteuid() != 0 or platform.system() != "Linux" or platform.machine() != "aarch64":
        raise SystemExit("Run with sudo on the ARM64 Raspberry Pi.")
    # Read and verify everything before installing or changing the service.
    template = (HERE / "mediamtx.yml.in").read_text()
    unit = (HERE / "mediamtx.service").read_bytes()
    with urllib.request.urlopen(URL, timeout=60) as response:
        archive = response.read()
    if hashlib.sha256(archive).hexdigest() != SHA256:
        raise SystemExit("Release checksum mismatch; nothing installed.")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        member = tar.getmember("mediamtx")
        if not member.isfile():
            raise SystemExit("Unexpected release archive.")
        binary = tar.extractfile(member).read()
    try:
        account = pwd.getpwnam("mediamtx")
        if account.pw_uid == 0:
            raise SystemExit("Refusing privileged service account.")
    except KeyError:
        run("useradd", "--system", "--user-group", "--home-dir", "/var/lib/mediamtx",
            "--no-create-home", "--shell", "/usr/sbin/nologin", "mediamtx")
    gid = grp.getgrnam("mediamtx").gr_gid
    config_dir = Path("/etc/mediamtx")
    config_dir.mkdir(exist_ok=True)
    os.chown(config_dir, 0, gid)
    os.chmod(config_dir, 0o750)
    credential_path = config_dir / "credentials.json"
    if credential_path.exists():
        credentials = json.loads(credential_path.read_text())
    else:
        credentials = {"jetson": secrets.token_urlsafe(32), "argos": secrets.token_urlsafe(32)}
    for key, marker in [("jetson", "@PUBLISH_HASH@"), ("argos", "@READ_HASH@")]:
        digest = base64.b64encode(hashlib.sha256(credentials[key].encode()).digest()).decode()
        template = template.replace(marker, "sha256:" + digest)
    write_file(credential_path, json.dumps(credentials).encode(), 0o600)
    write_file(Path("/usr/local/bin/mediamtx"), binary, 0o755)
    write_file(config_dir / "mediamtx.yml", template.encode(), 0o640, gid)
    write_file(Path("/etc/systemd/system/mediamtx.service"), unit, 0o644)
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "mediamtx.service")
    run("systemctl", "restart", "mediamtx.service")
    print(f"Installed MediaMTX {VERSION}; credentials retained in root-only {credential_path}.")


if __name__ == "__main__":
    main()
