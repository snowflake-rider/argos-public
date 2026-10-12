import asyncio
import json
import os
from pathlib import Path
import signal
import sys
import time
import wave

import httpx

from .config import Settings


class PipelineError(Exception):
    """A user-facing failure without credentials or model internals."""


async def command(argv, *, timeout, cwd, env=None):
    """Subprocess exit (including cancellation) releases each worker's CUDA memory."""
    proc = await asyncio.create_subprocess_exec(
        *map(str, argv), cwd=cwd, env=env,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await proc.wait()
        raise
    if proc.returncode:
        # Do not echo provider responses, transcriptions, or environment secrets.
        raise PipelineError(f"처리 프로그램이 종료됐습니다 (exit {proc.returncode}). Windows에서 scripts/doctor.py로 확인해 주세요.")


def inspect_wav(path, *, maximum_seconds, required_rate):
    try:
        with wave.open(str(path), "rb") as wav:
            frames, rate = wav.getnframes(), wav.getframerate()
            duration = frames / rate
            if (wav.getnchannels(), wav.getsampwidth(), rate) != (1, 2, required_rate):
                raise ValueError("format")
            if not 0.2 <= duration <= maximum_seconds:
                raise ValueError("duration")
    except (wave.Error, EOFError, OSError, ValueError, ZeroDivisionError) as exc:
        raise PipelineError(f"음성 파일을 확인해 주세요. 최대 {maximum_seconds}초까지 처리할 수 있어요.") from exc
    return duration


class Pipeline:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def readiness(self):
        missing = self.settings.missing_local()
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                response = await client.get(self.settings.ollama_url + "/api/tags")
                response.raise_for_status()
                names = {m.get("name") for m in response.json().get("models", [])}
                if self.settings.ollama_model not in names:
                    missing.append("Qwen 대화 모델 다운로드 필요: scripts/start.sh")
        except (httpx.HTTPError, ValueError, TypeError):
            missing.append("대화 모델 서버에 연결할 수 없습니다: scripts/start.sh")
        return missing

    async def unload_llm(self):
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                result = await client.post(self.settings.ollama_url + "/api/generate", json={
                    "model": self.settings.ollama_model, "stream": False, "keep_alive": 0,
                })
                result.raise_for_status()
        except httpx.HTTPError as exc:
            raise PipelineError("대화 모델의 GPU 메모리를 정리하지 못했습니다. Windows 서버 상태를 확인해 주세요.") from exc

    async def run(self, job):
        cfg = self.settings
        folder = job.folder
        started = time.monotonic()
        if job.input_audio:
            job.status = "transcribing"
            await self.unload_llm()
            normalized = folder / "input.wav"
            # Decode at most limit+1 seconds so oversized media is rejected, never silently truncated.
            await command([
                "ffmpeg", "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file,pipe",
                "-i", job.input_audio, "-t", str(cfg.max_audio_seconds + 1),
                "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", normalized,
            ], timeout=45, cwd=cfg.root)
            inspect_wav(normalized, maximum_seconds=cfg.max_audio_seconds + 0.1, required_rate=16000)
            transcription = folder / "transcription.json"
            await command([
                cfg.root / ".venv-asr/bin/python", cfg.root / "workers/asr.py",
                "--input", normalized, "--output", transcription, "--device", cfg.device,
            ], timeout=300, cwd=cfg.root)
            text = json.loads(transcription.read_text())["text"].strip()
            if not text or len(text) > 300:
                raise PipelineError("말씀을 인식하지 못했거나 너무 길어요. 식당 검색 요청을 짧게 다시 말해 주세요.")
            job.transcript = text
            job.timings["asr_s"] = round(time.monotonic() - started, 3)
            # Input recordings are no longer needed after transcription.
            normalized.unlink(missing_ok=True)
            job.input_audio.unlink(missing_ok=True)

        job.status = "searching"
        stage = time.monotonic()
        request_path, response_path = folder / "request.json", folder / "agent.json"
        request_path.write_text(json.dumps({
            "text": job.transcript, "latitude": job.latitude, "longitude": job.longitude,
        }, ensure_ascii=False), encoding="utf-8")
        child_env = dict(os.environ, OLLAMA_URL=cfg.ollama_url, OLLAMA_MODEL=cfg.ollama_model)
        try:
            await command([
                sys.executable, "-m", "voice_agent.agent_worker",
                "--input", request_path, "--output", response_path,
            ], timeout=240, cwd=cfg.root, env=child_env)
        finally:
            request_path.unlink(missing_ok=True)
            await self.unload_llm()
        result = json.loads(response_path.read_text())
        if not result.get("agent_used"):
            raise PipelineError(result.get("answer") or "식당 검색을 완료하지 못했어요. 다시 시도해 주세요.")
        job.answer = result["answer"]
        job.restaurants = result["restaurants"]
        job.timings["agent_s"] = round(time.monotonic() - stage, 3)
        if not job.answer or len(job.answer) > 600:
            raise PipelineError("음성으로 읽을 답변을 만들지 못했어요. 다시 시도해 주세요.")

        job.status = "speaking"
        stage = time.monotonic()
        answer_path = folder / "answer.txt"
        answer_path.write_text(job.answer, encoding="utf-8")
        await command([
            cfg.root / ".venv-tts/bin/python", cfg.root / "workers/tts.py",
            "--text-file", answer_path, "--output", folder / "answer.wav",
            "--reference", cfg.reference, "--reference-text", cfg.reference_text,
            "--device", cfg.device,
        ], timeout=600, cwd=cfg.root)
        inspect_wav(folder / "answer.wav", maximum_seconds=180, required_rate=24000)
        job.timings["tts_s"] = round(time.monotonic() - stage, 3)
        job.timings["total_s"] = round(time.monotonic() - started, 3)
        job.status = "completed"
