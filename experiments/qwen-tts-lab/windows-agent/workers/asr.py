#!/usr/bin/env python3
"""Recognize one Korean recording with Qwen3-ASR, then exit to free VRAM."""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
import time

if __package__:
    from .common import (ASR_MODEL, ASR_REVISION, LANGUAGE, MAX_ASR_SECONDS, cuda_device, inspect_wav,
                         model_snapshot, package_versions, runtime_check, write_json)
else:
    from common import (ASR_MODEL, ASR_REVISION, LANGUAGE, MAX_ASR_SECONDS, cuda_device, inspect_wav,
                        model_snapshot, package_versions, runtime_check, write_json)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--input", type=Path, help="PCM16 mono 16000 Hz WAV, 30 seconds plus 100 ms AAC padding tolerance")
    result.add_argument("--output", type=Path, help="Atomic JSON result path")
    result.add_argument("--device", default="cuda:0")
    result.add_argument("--cache-dir", type=Path, help="Hugging Face model cache directory")
    result.add_argument("--check", action="store_true", help="Check packages and CUDA without loading weights")
    result.add_argument("--download-only", action="store_true", help="Download the pinned model without loading it")
    return result


def run(args: argparse.Namespace) -> dict:
    device = cuda_device(args.device)
    if args.download_only:
        return {"model": ASR_MODEL, "revision": ASR_REVISION,
                "snapshot": model_snapshot(ASR_MODEL, ASR_REVISION, args.cache_dir)}
    source = None if args.check else inspect_wav(args.input, sample_rate=16000, max_seconds=MAX_ASR_SECONDS)

    import torch
    from qwen_asr import Qwen3ASRModel

    runtime = runtime_check(torch, device)
    runtime["packages"] = package_versions("qwen-asr", "transformers", "torchaudio")
    if args.check:
        return {"ok": True, "worker": "asr", "model": ASR_MODEL,
                "revision": ASR_REVISION, **runtime}
    started = time.monotonic()
    model = Qwen3ASRModel.from_pretrained(
        model_snapshot(ASR_MODEL, ASR_REVISION, args.cache_dir),
        dtype=torch.bfloat16,
        device_map=device,
        attn_implementation="sdpa",
        max_inference_batch_size=1,
        max_new_tokens=512,
    )
    with torch.inference_mode():
        results = model.transcribe(audio=str(args.input.resolve()), language=LANGUAGE)
    if len(results) != 1:
        raise RuntimeError("ASR did not return exactly one transcription")
    text = results[0].text.strip()
    if not text:
        raise RuntimeError("No speech was recognized; record a clear spoken query and try again")
    if len(text) > 2000:
        raise RuntimeError("ASR result exceeded the query limit")
    result = {
        "text": text,
        "language": LANGUAGE,
        "model": ASR_MODEL,
        "revision": ASR_REVISION,
        "source": source,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "peak_vram_gib": round(torch.cuda.max_memory_allocated(device) / 1024 ** 3, 3),
        "runtime": runtime,
    }
    write_json(args.output, result)
    return result


def main() -> int:
    command = parser()
    args = command.parse_args()
    if args.check and args.download_only:
        command.error("--check and --download-only are mutually exclusive")
    if not (args.check or args.download_only) and (args.input is None or args.output is None):
        command.error("--input and --output are required")
    try:
        # Third-party warnings/progress stay separate from the stdout JSON.
        with redirect_stdout(sys.stderr):
            result = run(args)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
