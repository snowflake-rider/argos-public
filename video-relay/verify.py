#!/usr/bin/env python3
"""Service/authentication smoke check on the Pi; does not publish camera frames."""
import base64
import json
from pathlib import Path
import socket
import urllib.error
import urllib.request


def rtsp_status(password=None):
    headers = ""
    if password:
        auth = base64.b64encode(("argos:" + password).encode()).decode()
        headers = f"Authorization: Basic {auth}\r\n"
    request = ("DESCRIBE rtsp://127.0.0.1:8554/camera RTSP/1.0\r\n"
               "CSeq: 1\r\nAccept: application/sdp\r\n" + headers + "\r\n")
    with socket.create_connection(("127.0.0.1", 8554), timeout=10) as connection:
        connection.sendall(request.encode())
        return int(connection.recv(4096).split(b" ")[1])


def main():
    credentials = json.loads(Path("/etc/mediamtx/credentials.json").read_text())
    with urllib.request.urlopen("http://127.0.0.1:9997/v3/paths/list", timeout=5) as response:
        paths = json.load(response)["items"]
    camera = next(path for path in paths if path["name"] == "camera")
    assert rtsp_status() == 401, "Anonymous RTSP reading must be denied"
    assert rtsp_status("incorrect") == 401, "Invalid RTSP credentials must be denied"
    assert rtsp_status(credentials["argos"]) == (200 if camera["ready"] else 404)
    request = urllib.request.Request("http://127.0.0.1:8889/camera/whep", data=b"v=0\r\n",
                                     headers={"Content-Type": "application/sdp"})
    try:
        urllib.request.urlopen(request, timeout=10)
        raise AssertionError("Anonymous WHEP reading must be denied")
    except urllib.error.HTTPError as error:
        assert error.code == 401, f"Unexpected WHEP status: {error.code}"
    print("PASS: local API, camera path, RTSP authentication and anonymous WHEP rejection.")
    print("Camera publisher ready:", camera["ready"])


if __name__ == "__main__":
    main()
