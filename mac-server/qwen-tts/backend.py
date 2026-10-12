"""Resident, reference-conditioned Qwen3-TTS on the existing Apple Silicon runtime."""

from __future__ import annotations

import hashlib
import importlib.metadata
import io
from pathlib import Path
import sys
import time
import wave

MODEL = "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit"
REVISION = "e7dd0585652209fa0d7783659aad4e8a324de11c"
RUNTIME = {"mlx-audio": "0.5.8", "mlx": "0.32.3", "numpy": "2.5.4"}
REFERENCE_SHA256 = "b6b0e2763779d94bd73a56097baa1ffb34a39f8cb3a0ce1118ec994ecfcac217"
REFERENCE_TEXT_SHA256 = "239391bac1770aa55a53a7f8bbb743c722c0445f53ce8de3d690244f0669875c"
SAMPLE_RATE = 24_000
MAX_AUDIO_SECONDS = 120
MAX_WAV_BYTES = 6_000_000
MAX_TOKENS = 1_200


class SynthesisError(Exception):
    """No usable complete audio was generated; never return partial speech."""


def check_runtime() -> dict[str, str]:
    if sys.platform != "darwin" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Qwen-TTS requires the existing Apple Silicon Python 3.12 environment.")
    actual = {name: importlib.metadata.version(name) for name in RUNTIME}
    if actual != RUNTIME:
        raise RuntimeError(f"Qwen-TTS runtime must match the tested versions: {RUNTIME}")
    return actual


def check_reference(audio: Path, text: Path) -> str:
    """Validate the one approved voice asset, before touching the model or GPU."""
    if audio.stat().st_size > 1_000_000 or text.stat().st_size > 2_000:
        raise ValueError("Reference files are larger than expected.")
    if hashlib.sha256(audio.read_bytes()).hexdigest() != REFERENCE_SHA256:
        raise ValueError("Reference WAV does not match the verified 19–35 second excerpt.")
    transcript = text.read_bytes()
    if hashlib.sha256(transcript).hexdigest() != REFERENCE_TEXT_SHA256:
        raise ValueError("Reference transcript does not match the verified excerpt.")
    with wave.open(str(audio), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getnframes()) != (
            1, 2, SAMPLE_RATE, 16 * SAMPLE_RATE
        ):
            raise ValueError("Reference must be the 16-second PCM16 mono 24 kHz WAV.")
    return transcript.decode("utf-8").strip()


def pcm16_wav(audio) -> bytes:
    """Bound and validate before producing an in-memory WAV; never amplify quiet speech."""
    import numpy as np

    samples = np.asarray(audio, dtype=np.float32)
    if samples.ndim != 1 or not (SAMPLE_RATE // 2 <= samples.size <= SAMPLE_RATE * MAX_AUDIO_SECONDS):
        raise SynthesisError("Generated audio has invalid dimensions or duration.")
    if not np.isfinite(samples).all():
        raise SynthesisError("Generated audio contains invalid samples.")
    peak = float(np.max(np.abs(samples)))
    if peak == 0:
        raise SynthesisError("Generated audio is silent.")
    samples = samples * min(1.0, 0.99 / peak)
    if float(np.sqrt(np.mean(samples ** 2))) < 0.0001:
        raise SynthesisError("Generated audio is silent.")
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(np.rint(samples * 32767).astype("<i2").tobytes())
    value = output.getvalue()
    if len(value) > MAX_WAV_BYTES:
        raise SynthesisError("Generated WAV exceeds the response limit.")
    return value


class QwenBackend:
    """Used by one synthesis call at a time; model and its reference cache stay resident."""

    def __init__(self, reference: Path, reference_text: Path):
        check_runtime()
        self.reference_text = check_reference(reference, reference_text)
        import mlx.core as mx
        from huggingface_hub import snapshot_download
        from mlx_audio.tts.utils import load_model
        from mlx_audio.utils import load_audio

        if not mx.metal.is_available():
            raise RuntimeError("Apple Metal is unavailable; Qwen-TTS cannot start.")
        # No background downloads or duplicate model weights at runtime.
        model_path = snapshot_download(MODEL, revision=REVISION, local_files_only=True)
        self.model = load_model(model_path)
        if self.model.config.tts_model_type != "base" or self.model.speaker_encoder is None:
            raise RuntimeError("The pinned Qwen Base model with speaker encoder is required.")
        if not self.model.speech_tokenizer.has_encoder or self.model.sample_rate != SAMPLE_RATE:
            raise RuntimeError("The pinned speech tokenizer with full cloning support is required.")
        self.reference = load_audio(str(reference), sample_rate=SAMPLE_RATE)
        mx.eval(self.reference)

    def synthesize(self, text: str) -> bytes:
        import mlx.core as mx

        results = []
        audio = None
        try:
            mx.random.seed(42)
            results = list(self.model.generate(
                text=text, lang_code="korean", ref_audio=self.reference,
                ref_text=self.reference_text, temperature=0.7,
                max_tokens=MAX_TOKENS, stream=False, verbose=False,
            ))
            if not results or any(part.token_count >= MAX_TOKENS for part in results):
                raise SynthesisError("Qwen did not finish naturally before its token limit.")
            if any(part.sample_rate != SAMPLE_RATE for part in results):
                raise SynthesisError("Qwen returned an unexpected sample rate.")
            if sum(part.audio.size for part in results) > SAMPLE_RATE * MAX_AUDIO_SECONDS:
                raise SynthesisError("Qwen returned audio longer than the response limit.")
            audio = mx.concatenate([part.audio for part in results])
            mx.eval(audio)
            return pcm16_wav(audio)
        finally:
            # Clear temporary generation allocations, preserving model/reference tensors.
            results.clear()
            audio = None
            mx.clear_cache()
