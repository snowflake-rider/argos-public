import asyncio
from pathlib import Path
import time
import wave

from fastapi.testclient import TestClient

from voice_agent.app import create_app
from voice_agent.config import Settings
from voice_agent.pipeline import PipelineError

TOKEN = "test-only-token-" + "x" * 32
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


class TestPipeline:
    __test__ = False

    def __init__(self, failure=False, delay=0):
        self.failure, self.delay = failure, delay

    async def readiness(self):
        return []

    async def run(self, job):
        job.status = "searching"
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.failure:
            raise PipelineError("검색 서버에 연결할 수 없어요.")
        job.answer = "테스트에서만 사용하는 응답입니다."
        with wave.open(str(job.folder / "answer.wav"), "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", "NONE"))
            wav.writeframes(b"\x01\x00" * 24000)
        job.status = "completed"


def client_for(tmp_path, **kwargs):
    cfg = Settings(root=tmp_path, access_token=TOKEN, retention_seconds=1)
    app = create_app(cfg, TestPipeline(**kwargs))
    return TestClient(app)


def submit(client):
    return client.post("/api/text-queries", headers=HEADERS, json={
        "text": "근처 식당 다섯 개 찾아줘", "latitude": 37.5, "longitude": 127.0, "accuracy_m": 10,
    })


def terminal(client, identifier):
    for _ in range(100):
        response = client.get(f"/api/queries/{identifier}", headers=HEADERS)
        data = response.json()
        if data.get("status") in ("failed", "completed"):
            return data
        time.sleep(0.01)
    raise AssertionError("Job failed to finish")


def test_auth_precedes_body_handling(tmp_path):
    with client_for(tmp_path) as client:
        assert client.get("/api/health").status_code == 401
        assert client.post("/api/queries", content=b"not-multipart").status_code == 401
        assert client.get("/api/health", headers=HEADERS).json()["ready"]


def test_text_request_returns_protected_playable_wav(tmp_path):
    with client_for(tmp_path) as client:
        result = submit(client)
        assert result.status_code == 202
        job = terminal(client, result.json()["id"])
        assert job["status"] == "completed"
        assert job["transcript"] == "근처 식당 다섯 개 찾아줘"
        assert client.get(job["audio_url"]).status_code == 401
        audio = client.get(job["audio_url"], headers=HEADERS)
        assert audio.content.startswith(b"RIFF")
        assert audio.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in audio.headers["content-security-policy"]


def test_concurrent_gpu_job_is_rejected(tmp_path):
    with client_for(tmp_path, delay=0.2) as client:
        first = submit(client)
        assert first.status_code == 202
        assert submit(client).status_code == 409
        assert terminal(client, first.json()["id"])["status"] == "completed"


def test_failure_does_not_publish_audio(tmp_path):
    with client_for(tmp_path, failure=True) as client:
        result = submit(client)
        job = terminal(client, result.json()["id"])
        assert job["status"] == "failed" and job["audio_url"] is None
        assert job["error"] == "검색 서버에 연결할 수 없어요."
        assert client.get(f"/api/queries/{job['id']}/audio", headers=HEADERS).status_code == 404


def test_invalid_location_and_empty_text(tmp_path):
    with client_for(tmp_path) as client:
        for extra in ({"latitude": 91}, {"longitude": -181}, {"accuracy_m": 1001}, {"text": "   "}, {"latitude": True}):
            request = {"text": "식당", "latitude": 37, "longitude": 127, **extra}
            assert client.post("/api/text-queries", headers=HEADERS, json=request).status_code == 422
        result = client.post("/api/queries", headers=HEADERS, files={"audio": ("x.m4a", b"audio")},
                             data={"latitude": "nan", "longitude": "127"})
        assert result.status_code == 422
        result = client.post("/api/text-queries", headers={**HEADERS, "Content-Type": "application/json"},
                             content='{"text":"식당", "latitude":NaN, "longitude":127}')
        assert result.status_code == 422


def test_empty_upload_and_large_body_are_rejected(tmp_path):
    with client_for(tmp_path) as client:
        response = client.post("/api/queries", headers=HEADERS,
                               files={"audio": ("voice.m4a", b"")}, data={"latitude": "37", "longitude": "127"})
        assert response.status_code == 422
        response = client.post("/api/queries", headers={**HEADERS, "Content-Length": "99999999"}, content=b"x")
        assert response.status_code == 413


def test_completed_files_expire_and_ids_cannot_traverse(tmp_path):
    with client_for(tmp_path) as client:
        result = submit(client)
        identifier = result.json()["id"]
        terminal(client, identifier)
        job = client.app.state.jobs[identifier]
        job.finished_at = time.time() - 10
        client.app.state.expire()
        assert not job.folder.exists()
        assert client.get(f"/api/queries/{identifier}", headers=HEADERS).status_code == 404
        assert client.get("/api/queries/not-a-uuid", headers=HEADERS).status_code == 404
