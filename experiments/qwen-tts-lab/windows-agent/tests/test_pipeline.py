import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import pytest

from voice_agent.app import Job
from voice_agent.config import Settings
from voice_agent.pipeline import Pipeline, PipelineError, command, inspect_wav


def wav_file(path, rate=16000, seconds=1):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "NONE"))
        output.writeframes(b"\x10\x00" * int(seconds * rate))


def test_pipeline_stages_release_llm_before_tts(tmp_path, monkeypatch):
    order = []
    folder = tmp_path / "job"
    folder.mkdir()
    uploaded = folder / "upload"
    uploaded.write_bytes(b"test input stand-in")

    class TracedPipeline(Pipeline):
        async def unload_llm(self):
            order.append("unload_llm")

    async def fake_command(argv, **kwargs):
        args = [str(item) for item in argv]
        if args[0] == "ffmpeg":
            order.append("decode")
            wav_file(Path(args[-1]))
        elif "workers/asr.py" in args[1]:
            order.append("asr")
            Path(args[args.index("--output") + 1]).write_text(json.dumps({"text": "근처 식당 다섯 개 찾아줘"}))
        elif "voice_agent.agent_worker" in args:
            order.append("agent")
            request = json.loads(Path(args[args.index("--input") + 1]).read_text())
            assert request["latitude"] == 37.5
            assert set(request) == {"text", "latitude", "longitude"}
            Path(args[args.index("--output") + 1]).write_text(json.dumps({
                "agent_used": True, "answer": "테스트에서 검증한 응답", "restaurants": [],
            }))
        else:
            order.append("tts")
            assert args[args.index("--reference") + 1].endswith("assets/reference-19-35.wav")
            assert args[args.index("--reference-text") + 1].endswith("assets/reference-19-35.txt")
            assert order[-2] == "unload_llm"
            wav_file(Path(args[args.index("--output") + 1]), rate=24000)

    monkeypatch.setattr("voice_agent.pipeline.command", fake_command)
    job = Job("test", folder, 37.5, 127, input_audio=uploaded)
    asyncio.run(TracedPipeline(Settings(root=tmp_path)).run(job))
    assert order == ["unload_llm", "decode", "asr", "agent", "unload_llm", "tts"]
    assert job.status == "completed" and not uploaded.exists()
    assert set(job.timings) == {"asr_s", "agent_s", "tts_s", "total_s"}


def test_failed_agent_is_never_presented_as_success(tmp_path, monkeypatch):
    folder = tmp_path / "job"
    folder.mkdir()
    calls = []

    class TracedPipeline(Pipeline):
        async def unload_llm(self):
            calls.append("unload")

    async def fake_command(argv, **kwargs):
        assert "voice_agent.agent_worker" in argv
        Path(argv[argv.index("--output") + 1]).write_text(json.dumps({
            "agent_used": False, "answer": "검색 서버에 연결할 수 없어요.", "restaurants": [],
        }))
        calls.append("agent")

    monkeypatch.setattr("voice_agent.pipeline.command", fake_command)
    with pytest.raises(PipelineError, match="검색 서버"):
        asyncio.run(TracedPipeline(Settings(root=tmp_path)).run(Job("test", folder, 37, 127, transcript="식당")))
    assert calls == ["agent", "unload"]
    assert not (folder / "answer.wav").exists()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
@pytest.mark.parametrize("codec,extension", [("aac", "m4a"), ("libopus", "webm")])
def test_real_safari_and_browser_containers_decode(tmp_path, codec, extension):
    original = tmp_path / "source.wav"
    wav_file(original)
    encoded, decoded = tmp_path / ("upload." + extension), tmp_path / "decoded.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(original), "-c:a", codec, str(encoded)], check=True)
    asyncio.run(command(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                         "-i", encoded, "-t", "31", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", decoded],
                        timeout=10, cwd=tmp_path))
    assert 0.9 < inspect_wav(decoded, maximum_seconds=30.1, required_rate=16000) < 1.2


def test_worker_timeout_kills_child_before_return(tmp_path):
    marker = tmp_path / "after-timeout"
    script = "import time,pathlib;time.sleep(1);pathlib.Path('after-timeout').write_text('bad')"

    async def run():
        with pytest.raises(asyncio.TimeoutError):
            await command([sys.executable, "-c", script], timeout=0.05, cwd=tmp_path)
        await asyncio.sleep(1.1)

    asyncio.run(run())
    assert not marker.exists()
