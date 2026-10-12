"""Small validation and runtime helpers shared by the isolated speech workers."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any
import wave


ASR_MODEL = "Qwen/Qwen3-ASR-0.6B"
ASR_REVISION = "5eb144179a02acc5e5ba31e748d22b0cf3e303b0"
TTS_MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
TTS_REVISION = "fd4b254389122332181a7c3db7f27e918eec64e3"
LANGUAGE = "Korean"
MAX_SPEECH_CHARACTERS = 600
OUTPUT_SAMPLE_RATE = 24000
# Safari's 30-second AAC recording may decode with a small codec padding tail.
MAX_ASR_SECONDS = 30.1


def cuda_device(value: str) -> str:
    if not re.fullmatch(r"cuda(?::[0-9]+)?", value):
        raise ValueError("device must be cuda or cuda:N; these workers require an NVIDIA GPU")
    return "cuda:0" if value == "cuda" else value


def read_text(path: Path, *, max_characters: int) -> str:
    # UTF-8 needs at most four bytes per code point. Bound the read before decode.
    with path.open("rb") as handle:
        raw = handle.read(4 * max_characters + 1)
    if len(raw) > 4 * max_characters:
        raise ValueError(f"text file exceeds {max_characters} characters")
    text = raw.decode("utf-8-sig").strip()
    if not text:
        raise ValueError("text file must not be empty")
    if len(text) > max_characters:
        raise ValueError(f"text file exceeds {max_characters} characters")
    if any(ord(character) < 32 and character not in "\n\r\t" for character in text):
        raise ValueError("text file contains a control character")
    return text


def inspect_wav(
    path: Path, *, sample_rate: int, min_seconds: float = 0.2, max_seconds: float = 30.0
) -> dict[str, Any]:
    # Our callers convert phone recordings with FFmpeg before running this worker.
    # Reject a bogus header or oversized payload before it reaches a model loader.
    if path.stat().st_size > int(max_seconds * sample_rate * 2) + 65536:
        raise ValueError(f"WAV exceeds the {max_seconds:g}-second upload limit")
    with wave.open(str(path), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getcomptype()) != (1, 2, "NONE"):
            raise ValueError("WAV must be uncompressed PCM16 mono")
        if wav.getframerate() != sample_rate:
            raise ValueError(f"WAV sample rate must be {sample_rate} Hz")
        frames = wav.getnframes()
        seconds = frames / sample_rate
        if not min_seconds <= seconds <= max_seconds:
            raise ValueError(f"WAV duration must be between {min_seconds:g} and {max_seconds:g} seconds")
        if len(wav.readframes(frames)) != frames * 2:
            raise ValueError("WAV payload is truncated")
    return {
        "sample_rate": sample_rate,
        "channels": 1,
        "frames": frames,
        "seconds": seconds,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False) as handle:
            name = handle.name
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        os.replace(name, path)
    finally:
        if name is not None:
            Path(name).unlink(missing_ok=True)


def model_snapshot(model: str, revision: str, cache_dir: Path | None) -> str:
    from huggingface_hub import snapshot_download

    # The official wrappers load their processor separately without forwarding
    # revision/cache_dir. A pinned local snapshot keeps every component together.
    return snapshot_download(
        repo_id=model,
        revision=revision,
        cache_dir=str(cache_dir) if cache_dir else None,
        allow_patterns=["*.json", "*.txt", "*.safetensors"],
    )


def runtime_check(torch: Any, device: str) -> dict[str, Any]:
    device = cuda_device(device)
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable. In WSL2, check nvidia-smi and rerun scripts/setup.sh.")
    index = int(device.split(":")[1])
    if index >= torch.cuda.device_count():
        raise ValueError(f"CUDA device {index} does not exist")
    torch.cuda.set_device(index)
    if not torch.cuda.is_bf16_supported():
        raise RuntimeError("The selected GPU/runtime does not support bfloat16")

    # Exercise a kernel: detecting a GPU alone does not establish Blackwell
    # wheel compatibility (old wheels can report CUDA available but fail here).
    with torch.inference_mode():
        probe = torch.ones((16, 16), device=device, dtype=torch.bfloat16)
        if not bool(torch.isfinite(probe @ probe).all().item()):
            raise RuntimeError("CUDA bfloat16 kernel check failed")
    torch.cuda.synchronize(index)
    del probe
    torch.cuda.empty_cache()
    properties = torch.cuda.get_device_properties(index)
    return {
        "device": device,
        "gpu": properties.name,
        "total_vram_gib": round(properties.total_memory / (1024 ** 3), 2),
        "compute_capability": list(torch.cuda.get_device_capability(index)),
        "torch": torch.__version__,
        "cuda_runtime": torch.version.cuda,
        "dtype": "bfloat16",
        "attention": "sdpa",
    }


def package_versions(*names: str) -> dict[str, str]:
    return {name: importlib.metadata.version(name) for name in names}


def write_audio(path: Path, audio: Any, sample_rate: int) -> dict[str, Any]:
    import numpy as np

    if sample_rate != OUTPUT_SAMPLE_RATE:
        raise ValueError(f"TTS returned {sample_rate} Hz; expected {OUTPUT_SAMPLE_RATE} Hz")
    samples = np.asarray(audio, dtype=np.float32)
    if samples.ndim == 2 and samples.shape[1] == 1:
        samples = samples[:, 0]
    if samples.ndim != 1:
        raise ValueError("TTS returned a non-mono waveform")
    if not 0.2 <= samples.size / sample_rate <= 120:
        raise ValueError("TTS returned empty, too short, or excessively long audio")
    if not np.isfinite(samples).all():
        raise ValueError("TTS returned non-finite audio")
    peak = float(np.max(np.abs(samples)))
    rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
    if rms < 1e-5:
        raise ValueError("TTS returned silent audio")
    # Preserve normal speech gain; attenuate only to prevent PCM16 clipping.
    gain = min(1.0, 0.99 / peak)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.",
                                         suffix=".wav", delete=False) as handle:
            name = handle.name
        pcm = np.rint(samples * gain * 32767).astype("<i2")
        with wave.open(name, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(sample_rate)
            output.writeframes(pcm.tobytes())
        details = inspect_wav(Path(name), sample_rate=sample_rate, max_seconds=120)
        os.replace(name, path)
    finally:
        if name is not None:
            Path(name).unlink(missing_ok=True)
    return {**details, "peak_before_gain": peak, "rms_before_gain": rms, "gain": gain}
