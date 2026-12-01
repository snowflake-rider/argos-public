import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
import hmac
import logging
from pathlib import Path
import shutil
import time
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Settings, load_settings
from .pipeline import Pipeline, PipelineError

LOGGER = logging.getLogger("voice-agent")


@dataclass
class Job:
    id: str
    folder: Path
    latitude: float
    longitude: float
    input_audio: Path | None = None
    status: str = "queued"
    transcript: str = ""
    answer: str = ""
    restaurants: list = field(default_factory=list)
    timings: dict = field(default_factory=dict)
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def public(self):
        return {
            "id": self.id, "status": self.status, "transcript": self.transcript,
            "answer": self.answer, "restaurants": self.restaurants,
            "timings": self.timings, "error": self.error,
            "audio_url": f"/api/queries/{self.id}/audio" if self.status == "completed" else None,
        }


class RequestGuards:
    def __init__(self, app, settings):
        self.app, self.settings = app, settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        if scope["path"].startswith("/api/"):
            expected = ("Bearer " + self.settings.access_token).encode()
            supplied = headers.get(b"authorization", b"")
            if len(self.settings.access_token) < 32 or not hmac.compare_digest(supplied, expected):
                return await JSONResponse({"detail": "설정에서 서버 연결 키를 확인해 주세요."}, status_code=401)(scope, receive, send)
        maximum = self.settings.max_upload_bytes + 65536
        try:
            if int(headers.get(b"content-length", b"0")) > maximum:
                return await JSONResponse({"detail": "음성 파일은 8MB 이하로 보내 주세요."}, status_code=413)(scope, receive, send)
        except ValueError:
            return await JSONResponse({"detail": "잘못된 요청입니다."}, status_code=400)(scope, receive, send)
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > maximum:
                raise StarletteHTTPException(413, "음성 파일이 너무 큽니다.")
            return message

        async def secured_send(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + [
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"permissions-policy", b"microphone=(self), geolocation=(self), camera=()"),
                    (b"content-security-policy", b"default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
                ]
            await send(message)

        await self.app(scope, limited_receive, secured_send)


class Coordinates(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    latitude: float = Field(ge=-90, le=90, strict=True)
    longitude: float = Field(ge=-180, le=180, strict=True)
    accuracy_m: float = Field(default=0, ge=0, le=1000, strict=True)


class TextQuery(Coordinates):
    text: str = Field(min_length=1, max_length=300)


def create_app(settings: Settings | None = None, pipeline=None):
    cfg = settings or load_settings()
    runner = pipeline or Pipeline(cfg)
    jobs: dict[str, Job] = {}
    active: asyncio.Task | None = None
    accepting = asyncio.Lock()
    cfg.work_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    def busy():
        return active is not None and not active.done()

    def expire():
        now = time.time()
        for identifier, job in list(jobs.items()):
            if job.finished_at and now - job.finished_at > cfg.retention_seconds:
                shutil.rmtree(job.folder, ignore_errors=True)
                del jobs[identifier]
        # Sweep files from an earlier server run, but only this app's UUID directories.
        for path in cfg.work_dir.iterdir():
            try:
                UUID(path.name)
                stale = path.name not in jobs and now - path.stat().st_mtime > cfg.retention_seconds
                if path.is_dir() and stale:
                    shutil.rmtree(path)
            except (ValueError, OSError):
                continue

    async def cleanup_loop():
        while True:
            expire()
            await asyncio.sleep(60)

    @asynccontextmanager
    async def lifespan(app):
        cleaner = asyncio.create_task(cleanup_loop())
        yield
        cleaner.cancel()
        with suppress(asyncio.CancelledError):
            await cleaner
        if busy():
            active.cancel()
            with suppress(asyncio.CancelledError):
                await active

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(RequestGuards, settings=cfg)
    app.state.jobs = jobs
    app.state.expire = expire

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        # Never echo untrusted JSON, including NaN/Infinity, in an error body.
        return JSONResponse({"detail": "현재 위치와 요청을 확인해 주세요. 글은 300자, 녹음은 30초까지 보낼 수 있어요."}, status_code=422)

    async def execute(job):
        try:
            await runner.run(job)
            if job.status != "completed":
                raise PipelineError("음성 처리를 완료하지 못했어요.")
        except asyncio.CancelledError:
            job.status, job.error = "failed", "서버가 종료되어 요청이 중단됐어요. 다시 시도해 주세요."
            raise
        except PipelineError as exc:
            job.status, job.error = "failed", str(exc)
        except asyncio.TimeoutError:
            job.status, job.error = "failed", "처리 시간이 초과됐어요. Windows 서버의 모델 상태를 확인해 주세요."
        except Exception as exc:
            # Class only: no credentials, locations or transcript in access logs.
            LOGGER.error("Job %s failed (%s)", job.id, type(exc).__name__)
            job.status, job.error = "failed", "서버에서 처리하지 못했어요. scripts/doctor.py로 상태를 확인해 주세요."
        finally:
            job.finished_at = time.time()
            for filename in ("upload", "input.wav", "request.json", "transcription.json", "agent.json", "answer.txt"):
                (job.folder / filename).unlink(missing_ok=True)

    async def ensure_ready():
        if busy():
            raise HTTPException(409, "앞선 요청을 처리하고 있어요. 끝난 뒤 다시 말해 주세요.")
        missing = await runner.readiness()
        if missing:
            raise HTTPException(503, " / ".join(missing))

    def start_job(coords, *, text="", folder=None, input_audio=None):
        nonlocal active
        identifier = folder.name if folder else str(uuid4())
        folder = folder or cfg.work_dir / identifier
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        job = Job(identifier, folder, coords.latitude, coords.longitude,
                  input_audio=input_audio, transcript=text)
        jobs[identifier] = job
        active = asyncio.create_task(execute(job))
        return {"id": identifier, "status": "queued"}

    def get_job(identifier):
        expire()
        try:
            canonical = str(UUID(identifier))
        except ValueError:
            raise HTTPException(404, "요청을 찾을 수 없어요.")
        job = jobs.get(canonical)
        if job is None:
            raise HTTPException(404, "요청이 만료됐거나 서버가 재시작됐어요. 다시 말해 주세요.")
        return job

    @app.get("/api/health")
    async def health():
        missing = await runner.readiness()
        return {"ready": not missing, "missing": missing, "busy": busy()}

    @app.post("/api/queries", status_code=202)
    async def voice_query(audio: UploadFile = File(...),
                          latitude: float = Form(..., ge=-90, le=90),
                          longitude: float = Form(..., ge=-180, le=180),
                          accuracy_m: float = Form(0, ge=0, le=1000)):
        try:
            coords = Coordinates(latitude=latitude, longitude=longitude, accuracy_m=accuracy_m)
        except ValueError:
            raise HTTPException(422, "현재 위치를 정확히 확인하지 못했어요. 위치 권한과 GPS를 확인해 주세요.")
        async with accepting:
            await ensure_ready()
            folder = cfg.work_dir / str(uuid4())
            folder.mkdir(mode=0o700)
            path = folder / "upload"
            try:
                size = 0
                with path.open("xb") as handle:
                    while chunk := await audio.read(65536):
                        size += len(chunk)
                        if size > cfg.max_upload_bytes:
                            raise HTTPException(413, "음성 파일은 8MB 이하로 보내 주세요.")
                        handle.write(chunk)
                if size == 0:
                    raise HTTPException(422, "녹음된 음성이 없어요. 다시 말해 주세요.")
                return start_job(coords, folder=folder, input_audio=path)
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            finally:
                await audio.close()

    @app.post("/api/text-queries", status_code=202)
    async def text_query(query: TextQuery):
        if not query.text.strip():
            raise HTTPException(422, "검색할 내용을 입력해 주세요.")
        async with accepting:
            await ensure_ready()
            return start_job(query, text=query.text.strip())

    @app.get("/api/queries/{identifier}")
    async def query_status(identifier: str):
        return get_job(identifier).public()

    @app.get("/api/queries/{identifier}/audio")
    async def query_audio(identifier: str):
        job = get_job(identifier)
        if job.status != "completed" or not (job.folder / "answer.wav").is_file():
            raise HTTPException(404, "아직 재생할 음성이 없어요.")
        return FileResponse(job.folder / "answer.wav", media_type="audio/wav", filename="answer.wav")

    @app.get("/")
    async def index():
        return FileResponse(cfg.root / "web/index.html", media_type="text/html")

    @app.get("/app.js")
    async def javascript():
        return FileResponse(cfg.root / "web/app.js", media_type="text/javascript")

    @app.get("/style.css")
    async def stylesheet():
        return FileResponse(cfg.root / "web/style.css", media_type="text/css")

    return app
