#!/usr/bin/env bash
set -euo pipefail
VOICE_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$VOICE_ROOT"
if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
  echo 'Run this installer inside Ubuntu 24.04 WSL2 on the NVIDIA Windows PC.' >&2
  exit 1
fi
command -v python3.12 >/dev/null || { echo 'Python 3.12 is required (Ubuntu 24.04: sudo apt install python3.12-venv).' >&2; exit 1; }
sudo apt-get update
sudo apt-get install -y python3.12-venv ffmpeg sox libsox-fmt-all libsndfile1 curl zstd openssl
umask 077
for voice_env in .venv .venv-asr .venv-tts; do
  python3.12 -m venv "$voice_env"
done
.venv/bin/python -m pip install --disable-pip-version-check -r requirements-web.lock
for voice_env in .venv-asr .venv-tts; do
  "$voice_env/bin/python" -m pip install --disable-pip-version-check \
    torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu130
done
.venv-asr/bin/python -m pip install --disable-pip-version-check -r requirements-asr.lock
.venv-tts/bin/python -m pip install --disable-pip-version-check -r requirements-tts.lock
for voice_env in .venv .venv-asr .venv-tts; do
  "$voice_env/bin/python" -m pip check
done
.venv-asr/bin/python workers/asr.py --check
.venv-tts/bin/python workers/tts.py --check

# Install a pinned user-local binary; do not change an existing Ollama service.
VOICE_OLLAMA_VERSION=0.40.3
if [[ ! -x .runtime/ollama/bin/ollama ]]; then
  mkdir -p .runtime/ollama
  VOICE_ARCHIVE="$(mktemp)"
  trap 'rm -f "$VOICE_ARCHIVE"' EXIT
  curl -fL --retry 3 "https://github.com/ollama/ollama/releases/download/v${VOICE_OLLAMA_VERSION}/ollama-linux-amd64.tar.zst" -o "$VOICE_ARCHIVE"
  VOICE_EXPECTED_SHA=ce6f8b671a699bf1ebafb28d60dbbabf4f37b30b499145fa308a8ba72de021d6
  VOICE_ACTUAL_SHA="$(sha256sum "$VOICE_ARCHIVE" | cut -d ' ' -f 1)"
  [[ "$VOICE_EXPECTED_SHA" == "$VOICE_ACTUAL_SHA" ]] || { echo 'Ollama checksum mismatch.' >&2; exit 1; }
  tar --zstd -xf "$VOICE_ARCHIVE" -C .runtime/ollama
  rm -f "$VOICE_ARCHIVE"
  trap - EXIT
fi
.venv/bin/python scripts/configure.py
.venv-asr/bin/python workers/asr.py --download-only
.venv-tts/bin/python workers/tts.py --download-only
echo 'Installed. Next: create HTTPS certificates (scripts/create-cert.py), then bash scripts/start.sh.'
