#!/bin/bash
# Serve one paced replay to Nano over the Mac's shared Ethernet interface.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]]; then
    printf 'Usage: bash stream-video.sh VIDEO_FILE [START_SECONDS]\n' >&2
    exit 2
fi
video=$1
start=${2:-0}
if [[ ! -f "$video" ]]; then
    printf 'Video file does not exist: %s\n' "$video" >&2
    exit 2
fi
command -v ffmpeg >/dev/null
bind=${ARGOS_STREAM_BIND:-192.168.2.1}
port=${ARGOS_STREAM_PORT:-8088}
printf 'Serving replay at http://%s:%s/replay.ts (one client, 640px wide, 10 FPS)\n' "$bind" "$port"
printf 'Source: %s, starting at %s seconds. Stop with Ctrl-C.\n' "$video" "$start"
exec ffmpeg -hide_banner -nostdin -loglevel warning \
    -re -ss "$start" -i "$video" -map 0:v:0 -an \
    -vf 'fps=10,scale=640:-2' \
    -c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p \
    -crf 23 -g 10 -keyint_min 10 -sc_threshold 0 -bf 0 \
    -f mpegts -flush_packets 1 -muxdelay 0 \
    -listen 1 "http://$bind:$port/replay.ts"
