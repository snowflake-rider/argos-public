"""Generate real Qwen3-TTS Base clones and retain reproducible local evidence."""

import argparse
from datetime import datetime
import gc
import hashlib
import importlib.metadata
import json
from pathlib import Path
import time
import unicodedata
import warnings
import wave
from zoneinfo import ZoneInfo

import mlx.core as mx
import numpy as np

LAB = Path(__file__).resolve().parent
MODEL = "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit"
REVISION = "e7dd0585652209fa0d7783659aad4e8a324de11c"
DEFAULT_TEXT = "안녕! 오늘도 신나게 출발해 보자. 준비됐으면 나를 따라와!"


def event(**values):
    print(json.dumps(values, ensure_ascii=False), flush=True)


def save_report(path, report):
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


def pcm16(path, audio, rate):
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not len(samples) or not np.isfinite(samples).all():
        raise ValueError("Generated audio is empty or contains non-finite values")
    peak = float(np.max(np.abs(samples)))
    gain = min(1.0, 0.99 / peak) if peak else 1.0
    stored = samples * gain
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(np.rint(stored * 32767).astype("<i2").tobytes())
    with wave.open(str(path), "rb") as wav:
        assert wav.getnframes() == len(samples)
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, rate)
    return {
        "samples": len(samples), "sample_rate": rate,
        "duration_s": len(samples) / rate,
        "raw_peak": peak, "gain": gain,
        "rms": float(np.sqrt(np.mean(stored ** 2))),
        "clipped_samples": int(np.count_nonzero(np.abs(stored) >= 1)),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def embedding(model, audio):
    value = model.extract_speaker_embedding(audio, sr=24000)
    mx.eval(value)
    return np.asarray(value, dtype=np.float64).reshape(-1)


def normalized(text):
    return "".join(c.lower() for c in unicodedata.normalize("NFC", text) if c.isalnum())


def character_error_rate(expected, actual):
    expected, actual = normalized(expected), normalized(actual)
    row = list(range(len(actual) + 1))
    for i, a in enumerate(expected, 1):
        next_row = [i]
        for j, b in enumerate(actual, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (a != b)))
        row = next_row
    return row[-1] / max(1, len(expected))


def verify_speech(report, output):
    from mlx_audio.stt.utils import load_model
    from transformers import WhisperProcessor

    event(event="asr_start")
    # This older converted checkpoint has tiktoken data but no HF processor.
    # Supply its matching official processor explicitly for mlx-audio 0.5.8.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Could not load WhisperProcessor.*")
        recognizer = load_model("mlx-community/whisper-large-v3-turbo-4bit")
    recognizer._processor = WhisperProcessor.from_pretrained("openai/whisper-large-v3-turbo")
    for item in report["outputs"]:
        recognized = recognizer.generate(
            str(output / item["file"]), language="ko", temperature=0,
            return_timestamps=True, verbose=None,
        )
        item["asr"] = {
            "model": "mlx-community/whisper-large-v3-turbo-4bit",
            "text": recognized.text,
            "character_error_rate": character_error_rate(report["text"], recognized.text),
            "normalized_exact_match": normalized(report["text"]) == normalized(recognized.text),
        }
        save_report(output / "report.json", report)
        event(event="asr_result", mode=item["mode"], **item["asr"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument("--ref-audio", type=Path, default=LAB.parent.parent / "doraemon_ko_qwen_reference.wav")
    parser.add_argument("--ref-text-file", type=Path, default=LAB / "reference.txt")
    parser.add_argument("--mode", choices=("audio-only", "with-transcript", "compare"), default="compare")
    parser.add_argument("--include-control", action="store_true", help="Also synthesize without a reference for comparison")
    parser.add_argument("--verify", action="store_true", help="Transcribe generated speech and report character errors")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--max-tokens", type=int, default=600)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.text.strip():
        parser.error("--text must not be empty")
    reference = args.ref_audio.expanduser().resolve(strict=True)
    reference_text = None if args.mode == "audio-only" else args.ref_text_file.read_text().strip()
    if args.mode != "audio-only" and not reference_text:
        parser.error("The with-transcript mode requires a nonempty reference text file")
    output = args.output or LAB / "outputs" / datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y%m%d-%H%M%S")
    output = output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=False)

    from huggingface_hub import snapshot_download
    from mlx_audio.tts.utils import load_model
    from mlx_audio.utils import load_audio

    report = {
        "model": MODEL, "revision": REVISION,
        "runtime": {p: importlib.metadata.version(p) for p in ("mlx-audio", "mlx", "numpy", "transformers")},
        "reference": str(reference),
        "reference_sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
        "reference_text": reference_text,
        "reference_text_file": str(args.ref_text_file.resolve()) if reference_text else None,
        "reference_text_status": "Provided transcript; not manually verified" if reference_text else "Not used (audio-only)",
        "text": args.text, "language": "korean", "seed": args.seed,
        "temperature": args.temperature, "max_tokens": args.max_tokens,
        "similarity_note": "Speaker-encoder cosine is a relative diagnostic, not an identity percentage or proof of an audible match.",
        "outputs": [], "status": "running",
    }
    save_report(output / "report.json", report)
    event(event="load_start", model=MODEL, output=str(output))
    started = time.monotonic()
    model_path = snapshot_download(MODEL, revision=REVISION)
    model = load_model(model_path)
    if model.config.tts_model_type != "base" or model.speaker_encoder is None:
        raise RuntimeError("A Base model with its speaker encoder is required")
    if not model.speech_tokenizer.has_encoder:
        raise RuntimeError("The speech tokenizer encoder required for full cloning is missing")
    report["load_seconds"] = time.monotonic() - started
    ref_audio = load_audio(str(reference), sample_rate=model.sample_rate)
    ref_embedding = embedding(model, ref_audio)
    report["reference_duration_s"] = ref_audio.size / model.sample_rate
    modes = ["audio-only", "with-transcript"] if args.mode == "compare" else [args.mode]
    if args.include_control:
        modes.append("control")

    for mode in modes:
        event(event="generation_start", mode=mode, text=args.text)
        mx.random.seed(args.seed)
        started = time.monotonic()
        results = list(model.generate(
            text=args.text, lang_code="korean",
            ref_audio=None if mode == "control" else ref_audio,
            ref_text=reference_text if mode == "with-transcript" else None,
            temperature=args.temperature, max_tokens=args.max_tokens,
            stream=False, verbose=False,
        ))
        elapsed = time.monotonic() - started
        if not results:
            raise RuntimeError(f"{mode}: no audio returned")
        audio = mx.concatenate([part.audio for part in results])
        mx.eval(audio)
        filename = mode + ".wav"
        stats = pcm16(output / filename, audio, model.sample_rate)
        candidate = embedding(model, audio)
        cosine = float(np.dot(ref_embedding, candidate) / (np.linalg.norm(ref_embedding) * np.linalg.norm(candidate)))
        capped = any(part.token_count >= args.max_tokens for part in results)
        item = {
            "mode": mode, "file": filename, **stats,
            "generation_seconds": elapsed,
            "seconds_per_audio_second": elapsed / stats["duration_s"],
            "generated_tokens": sum(part.token_count for part in results),
            "hit_token_limit": capped,
            "peak_memory_gb": max(part.peak_memory_usage for part in results),
            "reference_embedding_cosine": cosine,
        }
        report["outputs"].append(item)
        save_report(output / "report.json", report)
        event(event="generation_complete", **item)
        if capped or stats["rms"] < 0.0001 or stats["duration_s"] < 0.5:
            raise RuntimeError(f"{mode}: output was capped, silent, or too short; inspect report.json")
        del results, audio

    del model, ref_audio
    gc.collect()
    mx.clear_cache()
    if args.verify:
        verify_speech(report, output)
    report["status"] = "completed"
    save_report(output / "report.json", report)
    (output / "text.txt").write_text(args.text + "\n")
    event(event="complete", output=str(output))


if __name__ == "__main__":
    main()
