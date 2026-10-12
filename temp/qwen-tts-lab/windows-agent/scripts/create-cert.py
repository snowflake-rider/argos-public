#!/usr/bin/env python3
"""Create a private local CA and a short-lived server certificate for Safari."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="Windows PC LAN IPv4 or DNS name used by the iPhone")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "var/tls")
    args = parser.parse_args()
    try:
        host = str(ipaddress.ip_address(args.host))
        san = f"IP:{host}"
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", args.host):
            parser.error("Provide a plain IP address or DNS hostname, without scheme or port")
        san = f"DNS:{args.host}"
    os.umask(0o077)
    folder = args.output_dir.resolve()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    def openssl(*parts):
        subprocess.run(["openssl", *parts], cwd=folder, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    root_key, root_cert = folder / "ca.key", folder / "ca.pem"
    if root_key.exists() != root_cert.exists():
        parser.error("Incomplete local CA; preserve existing files and choose a new output directory")
    if not root_key.exists():
        openssl("req", "-x509", "-newkey", "rsa:3072", "-nodes", "-sha256", "-days", "3650",
                "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=Qwen Voice Local CA",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    # Keep the CA when a DHCP address changes so the iPhone need not trust a new CA.
    openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256",
            "-keyout", "server.key", "-out", "server.csr", "-subj", f"/CN={args.host}")
    (folder / "server.ext").write_text(
        f"subjectAltName={san},DNS:localhost,IP:127.0.0.1\n"
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n", encoding="ascii")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
            "-CAcreateserial", "-out", "server.pem", "-days", "180", "-sha256", "-extfile", "server.ext")
    openssl("x509", "-in", "ca.pem", "-outform", "DER", "-out", "qwen-voice-ca.cer")
    openssl("verify", "-CAfile", "ca.pem", "server.pem")
    (folder / "host.txt").write_text(args.host + "\n")
    print(f"Copy ONLY {folder / 'qwen-voice-ca.cer'} to the iPhone, install it and enable full SSL trust.")
    print(f"Then open https://{args.host}:8443 . Keep ca.key and server.key on this PC.")


if __name__ == "__main__":
    main()
