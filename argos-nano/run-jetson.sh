#!/bin/bash
set -euo pipefail
project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
models=${ARGOS_MODELS_DIR:-/home/nano08/workspace08/vision/yolo/native-env/workspace}
image=${ARGOS_YOLO_IMAGE:-}
if [[ -z "$image" ]]; then
    image=$(cat /home/nano08/workspace08/vision/yolo/docker-env/image-ref.txt)
fi
run_user=${ARGOS_RUN_USER:-nano08}
script=/app/detector.py
if [[ "${1:-}" == --validate-model ]]; then
    script=/app/validate_model.py
    shift
fi
args=(--rm --name argos-vision --runtime=nvidia --network=host --ipc=host
      --user "$(id -u "$run_user"):$(id -g "$run_user")"
      --group-add "$(getent group video | cut -d: -f3)"
      -e YOLO_CONFIG_DIR=/app/state/ultralytics -e MPLCONFIGDIR=/app/state/matplotlib
      -e UV_CACHE_DIR=/app/state/uv-cache -e OMP_NUM_THREADS=4 -e OPENBLAS_NUM_THREADS=4
      -v "$project:/app" -v "$models:/models:ro" -w /app)
mount_camera=true
camera_device=/dev/video0
detector_args=("$@")
for ((index=0; index<${#detector_args[@]}; index++)); do
    case "${detector_args[index]}" in
        --image|--image=*|--replay-url|--replay-url=*|-h|--help) mount_camera=false ;;
        --camera)
            index=$((index + 1))
            if ((index >= ${#detector_args[@]})); then
                printf '%s\n' '--camera requires a device path' >&2
                exit 2
            fi
            camera_device=${detector_args[index]} ;;
        --camera=*) camera_device=${detector_args[index]#--camera=} ;;
    esac
done
if [[ "$script" == /app/detector.py && "$mount_camera" == true ]]; then
    args+=(--device "$camera_device")
fi
exec docker run "${args[@]}" "$image" \
    uv run --no-project --no-managed-python --python /app/.venv/bin/python "$script" "$@"
