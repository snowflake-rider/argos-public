#!/usr/bin/env python3
"""Capture with the Pi C publisher; use the installed com.argos.tailscale-ingest-tunnel and JetStream events."""
import argparse
import math
import shlex
import subprocess


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seconds',type=float,default=600)
    p.add_argument('--size',default='640x480')
    p.add_argument('--fps',type=int,default=30)
    p.add_argument('--check',action='store_true')
    args=p.parse_args()
    if not math.isfinite(args.seconds) or args.seconds<=0: p.error('seconds must be positive and finite')
    command=['timeout','--signal=TERM','--kill-after=5',str(math.ceil(args.seconds)+30),
        '/home/pi/argos-pi/camera-stream/build/argos-camera','--transport','tcp',
        '--seconds',str(args.seconds),'--size',args.size,'--fps',str(args.fps)]
    if args.check: command.append('--check')
    subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=8','-o','ServerAliveInterval=10',
        '-o','ServerAliveCountMax=2','pi0805',shlex.join(command)],check=True)


if __name__=='__main__': main()
