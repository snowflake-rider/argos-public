#!/usr/bin/env python3
"""Temporary Pi webcam publisher. Run via sudo/systemd; never logs credentials.

Reads the relay's existing publish credential, then drops to pi before opening
FFmpeg and the webcam. No video is recorded and no boot service is installed.
"""
import json
import os
from pathlib import Path
import pwd
import signal
import subprocess
import sys
from urllib.parse import quote


def main():
    credentials = json.loads(Path('/etc/mediamtx/credentials.json').read_text())
    password = credentials['jetson']
    target = 'rtsp://jetson:' + quote(password, safe='') + '@127.0.0.1:8554/camera'
    account = pwd.getpwnam('pi')
    os.initgroups(account.pw_name, account.pw_gid)
    os.setgid(account.pw_gid)
    os.setuid(account.pw_uid)
    args = ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'warning',
            '-f', 'v4l2', '-input_format', 'h264', '-video_size', '1280x720',
            '-framerate', '30', '-i', '/dev/video0', '-an', '-c:v', 'copy',
            '-f', 'rtsp', '-rtsp_transport', 'tcp', target]
    process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    def stop(signum, frame):
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print('Publishing Pi USB webcam at 1280x720 / 30 fps to the local camera relay.', flush=True)
    try:
        for line in process.stderr:
            print(line.replace(target, 'rtsp://127.0.0.1:8554/camera')
                  .replace(password, '[redacted]').replace(quote(password, safe=''), '[redacted]'), end='', flush=True)
        return process.wait()
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

if __name__ == '__main__':
    sys.exit(main())
