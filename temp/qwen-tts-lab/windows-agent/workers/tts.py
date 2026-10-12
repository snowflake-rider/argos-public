#!/usr/bin/env python3
"""Synthesize one reply with the supplied Qwen3-TTS reference, then free VRAM."""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import hashlib
import json
from pathlib import Path
import sys
import time

if __package__:
    from .common import (LANGUAGE, MAX_SPEECH_CHARACTERS, TTS_MODEL, TTS_REVISION,
                         cuda_device, inspect_wav, model_snapshot, package_versions,
                         read_text, runtime_check, write_audio, write_json)
else:
    from common import (LANGUAGE, MAX_SPEECH_CHARACTERS, TTS_MODEL, TTS_REVISION,
                        cuda_device, inspect_wav, model_snapshot, package_versions,
                        read_text, runtime_check, write_audio, write_json)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--text-file", type=Path, help="UTF-8 reply, at most 600 characters")
    result.add_argument("--output", type=Path, help="Output PCM16 mono 24000 Hz WAV")
    result.add_argument("--reference", type=Path, help="PCM16 mono 24000 Hz reference WAV")
    result.add_argument("--reference-text", type=Path, help="UTF-8 transcript matching the reference")
    result.add_argument("--device", default="cuda:0")
    result.add_argument("--cache-dir", type=Path, help="Hugging Face model cache directory")
    result.add_argument("--check", action="store_true", help="Check packages and CUDA without loading weights")
    result.add_argument("--download-only", action="store_true", help="Download the pinned model without loading it")
    return result


def run(args: argparse.Namespace) -> dict:
    device = cuda_device(args.device)
    if args.download_only:
        return {"model": TTS_MODEL, "revision": TTS_REVISION,
                "snapshot": model_snapshot(TTS_MODEL, TTS_REVISION, args.cache_dir)}
    if not args.check:
        text = read_text(args.text_file, max_characters=MAX_SPEECH_CHARACTERS)
        reference_text = read_text(args.reference_text, max_characters=2000)
        reference = inspect_wav(args.reference, sample_rate=24000, min_seconds=1)
        if args.output.resolve() == args.reference.resolve():
            raise ValueError("Output must not overwrite the reference WAV")

    import torch
    from qwen_tts import Qwen3TTSModel

    runtime = runtime_check(torch, device)
    runtime["packages"] = package_versions("qwen-tts", "transformers", "torchaudio")
    if args.check:
        return {"ok": True, "worker": "tts", "model": TTS_MODEL,
                "revision": TTS_REVISION, **runtime}
    started = time.monotonic()
    torch.manual_seed(42)
    model = Qwen3TTSModel.from_pretrained(
        model_snapshot(TTS_MODEL, TTS_REVISION, args.cache_dir),
        device_map=device,
        dtype=torch.bfloat16,
        attn_implementation="sdpa",
    )
    with torch.inference_mode():
        # No pickled prompt cache: each short-lived process builds an official
        # prompt directly from the reference and matching transcript.
        prompt = model.create_voice_clone_prompt(
            ref_audio=str(args.reference.resolve()),
            ref_text=reference_text,
            x_vector_only_mode=False,
        )
        wavs, sample_rate = model.generate_voice_clone(
            text=text,
            language=LANGUAGE,
            voice_clone_prompt=prompt,
            non_streaming_mode=True,
            max_new_tokens=1536,
            do_sample=True,
            temperature=0.7,
        )
    if len(wavs) != 1:
        raise RuntimeError("TTS did not return exactly one waveform")
    audio = write_audio(args.output, wavs[0], sample_rate)
    result = {
        "model": TTS_MODEL,
        "revision": TTS_REVISION,
        "language": LANGUAGE,
        "text": text,
        "reference": reference,
        "reference_text_sha256": hashlib.sha256(reference_text.encode("utf-8")).hexdigest(),
        "audio": audio,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "peak_vram_gib": round(torch.cuda.max_memory_allocated(device) / 1024 ** 3, 3),
        "seed": 42,
        "temperature": 0.7,
        "runtime": runtime,
    }
    write_json(args.output.with_suffix(".json"), result)
    return result


def main() -> int:
    command = parser()
    args = command.parse_args()
    if args.check and args.download_only:
        command.error("--check and --download-only are mutually exclusive")
    if not (args.check or args.download_only) and any(
        value is None for value in (args.text_file, args.output, args.reference, args.reference_text)
    ):
        command.error("--text-file, --output, --reference and --reference-text are required")
    try:
        with redirect_stdout(sys.stderr):
            result = run(args)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
