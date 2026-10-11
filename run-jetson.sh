#!/bin/bash
set -euo pipefail
project=/home/nano08/workspace08/vision/argos-telemetry
models=/home/nano08/workspace08/vision/yolo/native-env/workspace
image=$(cat /home/nano08/workspace08/vision/yolo/docker-env/image-ref.txt)
script=/app/detector.py
if [[ "${1:-}" == --validate-model ]]; then
    script=/app/validate_model.py
    shift
fi
args=(--rm --name argos-vision --runtime=nvidia --network=host --ipc=host
      --user "$(id -u nano08):$(id -g nano08)"
      --group-add "$(getent group video | cut -d: -f3)"
      -e YOLO_CONFIG_DIR=/app/state/ultralytics -e MPLCONFIGDIR=/app/state/matplotlib
      -e UV_CACHE_DIR=/app/state/uv-cache -e OMP_NUM_THREADS=4 -e OPENBLAS_NUM_THREADS=4
      -v "$project:/app" -v "$models:/models:ro" -w /app)
mount_camera=true
for argument in "$@"; do
    case "$argument" in
        --image|--image=*|--replay-url|--replay-url=*) mount_camera=false ;;
    esac
done
if [[ "$script" == /app/detector.py && "$mount_camera" == true ]]; then
    args+=(--device /dev/video0)
fi
exec /usr/bin/docker run "${args[@]}" "$image" \
    uv run --no-project --no-managed-python --python /app/.venv/bin/python "$script" "$@"
