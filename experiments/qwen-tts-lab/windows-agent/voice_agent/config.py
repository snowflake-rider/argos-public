from dataclasses import dataclass
import os
from pathlib import Path
import shutil

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    root: Path = ROOT
    access_token: str = ""
    ollama_url: str = "http://127.0.0.1:11435"
    ollama_model: str = "qwen3:4b-instruct-2507-q4_K_M"
    device: str = "cuda:0"
    max_upload_bytes: int = 8 * 1024 * 1024
    max_audio_seconds: int = 30
    retention_seconds: int = 900

    @property
    def work_dir(self):
        return self.root / "var" / "jobs"

    @property
    def reference(self):
        return self.root / "assets" / "reference-19-35.wav"

    @property
    def reference_text(self):
        return self.root / "assets" / "reference-19-35.txt"

    def missing_local(self):
        missing = []
        if len(self.access_token) < 32:
            missing.append("서버 연결 키 설정 필요: scripts/setup.sh")
        for path, label in [
            (self.reference, "16초 참조 WAV"),
            (self.reference_text, "참조 대사"),
            (self.root / ".venv-asr/bin/python", "음성인식 실행 환경"),
            (self.root / ".venv-tts/bin/python", "음성합성 실행 환경"),
        ]:
            if not path.is_file():
                missing.append(f"{label} 없음: scripts/setup.sh 실행 필요")
        if shutil.which("ffmpeg") is None:
            missing.append("ffmpeg 설치 필요")
        return missing


def load_settings():
    load_dotenv(ROOT / ".env")
    return Settings(
        access_token=os.getenv("VOICE_ACCESS_TOKEN", ""),
        ollama_url=os.getenv("OLLAMA_URL", "http://127.0.0.1:11435").rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct-2507-q4_K_M"),
        device=os.getenv("VOICE_DEVICE", "cuda:0"),
    )
