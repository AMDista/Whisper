"""Aplicação FastAPI: API REST e interface web."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import subprocess
import unicodedata
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .config import (
    ALLOWED_EXTENSIONS,
    EXPORT_FORMATS,
    PROJECT_ROOT,
    SUPPORTED_LANGUAGES,
    SUPPORTED_MODELS,
    Settings,
)
from .db import Database
from .engine import EngineError, FasterWhisperEngine
from .exporter import MEDIA_TYPES, export_content
from .jobs import JobConflict, JobManager, MediaNotFound

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
ID_PATTERN_LEN = 32


def _valid_id(value: str) -> bool:
    return len(value) == ID_PATTERN_LEN and all(c in "0123456789abcdef" for c in value)


def _slugify(name: str) -> str:
    stem = Path(name).stem
    normalized = unicodedata.normalize("NFKD", stem)
    ascii_only = "".join(c for c in normalized if not unicodedata.combining(c))
    cleaned = "".join(c if (c.isalnum() or c in "-_ ") else "_" for c in ascii_only)
    cleaned = "_".join(cleaned.split()).strip("_")
    return cleaned or "transcricao"


def _probe_duration(path: Path) -> float | None:
    try:
        out = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nw=1:nk=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return round(float(out.stdout.strip()), 2)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    data = dict(job)
    data["vad"] = bool(job.get("vad"))
    data["timestamps"] = bool(job.get("timestamps"))
    done = job.get("status") == "done"
    data["has_transcript"] = bool(done and job.get("output_path"))
    data["formats"] = EXPORT_FORMATS if data["has_transcript"] else []
    output_path = job.get("output_path")
    if output_path:
        p = Path(output_path)
        if not p.exists():
            data["has_transcript"] = False
            data["formats"] = []
    return data


class TranscribeRequest(BaseModel):
    model: str | None = None
    language: str | None = "auto"
    task: Literal["transcribe", "translate"] = "transcribe"
    prompt: str | None = None
    hotwords: str | None = None
    vad: bool = True
    timestamps: bool = True


def create_app(settings: Settings | None = None, engine: Any | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.ensure_dirs()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    db = Database(settings.db_path)
    if engine is None:
        engine = FasterWhisperEngine(
            device=settings.device,
            compute_type=settings.compute_type,
            cpu_threads=settings.cpu_threads,
            model_cache_dir=settings.model_cache_dir,
        )
    manager = JobManager(db, settings, engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info(
            "Whisper Transcription %s — dados em %s, dispositivo %s (%s)",
            __version__,
            settings.data_dir,
            getattr(engine, "device", "?"),
            getattr(engine, "compute_type", "?"),
        )
        manager.start()
        try:
            yield
        finally:
            manager.stop()

    app = FastAPI(title="Whisper Transcription", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.engine = engine
    app.state.manager = manager

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # -- páginas -------------------------------------------------------

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    # -- API -----------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "device": getattr(engine, "device", "unknown"),
            "compute_type": getattr(engine, "compute_type", "unknown"),
            "default_model": settings.default_model,
            "models": SUPPORTED_MODELS,
            "languages": SUPPORTED_LANGUAGES,
            "formats": EXPORT_FORMATS,
            "max_upload_mb": settings.max_upload_mb,
        }

    @app.post("/api/media")
    async def upload_media(file: UploadFile = File(...)) -> JSONResponse:
        original_name = Path(file.filename or "").name.strip()
        if not original_name:
            raise HTTPException(status_code=400, detail="Nome de ficheiro inválido")
        extension = Path(original_name).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Formato não suportado. Formatos aceites: "
                    + ", ".join(sorted(ext.lstrip(".") for ext in ALLOWED_EXTENSIONS))
                ),
            )

        media_id = uuid.uuid4().hex
        dest_dir = settings.uploads_dir / media_id
        dest_dir.mkdir(parents=True, exist_ok=False)
        dest_path = dest_dir / f"source{extension}"
        limit = settings.max_upload_mb * 1024 * 1024
        hasher = hashlib.sha256()
        size = 0
        try:
            with open(dest_path, "wb") as out:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Ficheiro excede o limite de {settings.max_upload_mb} MB",
                        )
                    hasher.update(chunk)
                    out.write(chunk)
        except Exception:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise
        finally:
            await file.close()

        if size == 0:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise HTTPException(status_code=400, detail="Ficheiro vazio")

        sha256 = hasher.hexdigest()
        existing = db.find_media_by_sha(sha256)
        if existing is not None:
            shutil.rmtree(dest_dir, ignore_errors=True)
            payload = _public_media(existing, db)
            payload["duplicate"] = True
            return JSONResponse(payload, status_code=200)

        duration = _probe_duration(dest_path)
        media = db.insert_media(
            media_id=media_id,
            original_name=original_name,
            stored_path=str(dest_path),
            size=size,
            sha256=sha256,
            duration=duration,
        )
        payload = _public_media(media, db)
        payload["duplicate"] = False
        return JSONResponse(payload, status_code=201)

    @app.get("/api/media")
    def list_media() -> dict[str, Any]:
        media_list = db.list_media()
        jobs = db.list_jobs()
        by_media: dict[str, list[dict[str, Any]]] = {}
        for job in jobs:
            by_media.setdefault(job["media_id"], []).append(_public_job(job))
        payload = []
        for media in media_list:
            media_jobs = by_media.get(media["id"], [])
            payload.append(
                {
                    **media,
                    "jobs": media_jobs,
                    "active_job": next(
                        (j for j in media_jobs if j["status"] in ("queued", "processing")), None
                    ),
                }
            )
        return {"media": payload}

    @app.delete("/api/media/{media_id}")
    def delete_media(media_id: str) -> dict[str, Any]:
        if not _valid_id(media_id):
            raise HTTPException(status_code=404, detail="Ficheiro não encontrado")
        media = db.get_media(media_id)
        if media is None:
            raise HTTPException(status_code=404, detail="Ficheiro não encontrado")

        jobs = db.list_jobs(media_id)
        manager.cancel_media(media_id)
        db.delete_media(media_id)

        upload_dir = settings.uploads_dir / media_id
        if upload_dir.exists() and upload_dir.resolve().is_relative_to(settings.data_dir):
            shutil.rmtree(upload_dir, ignore_errors=True)
        for job in jobs:
            output_path = job.get("output_path")
            if output_path:
                p = Path(output_path).resolve()
                if p.is_relative_to(settings.transcripts_dir.resolve()):
                    p.unlink(missing_ok=True)
        return {"success": True}

    @app.post("/api/media/{media_id}/transcribe", status_code=202)
    def start_transcription(media_id: str, body: TranscribeRequest) -> dict[str, Any]:
        if not _valid_id(media_id):
            raise HTTPException(status_code=404, detail="Ficheiro não encontrado")
        model = body.model or settings.default_model
        if model not in SUPPORTED_MODELS:
            raise HTTPException(
                status_code=400, detail=f"Modelo inválido. Modelos: {', '.join(SUPPORTED_MODELS)}"
            )
        language = (body.language or "auto").strip().lower()
        if language not in SUPPORTED_LANGUAGES:
            raise HTTPException(
                status_code=400,
                detail=f"Idioma inválido. Idiomas: {', '.join(SUPPORTED_LANGUAGES)}",
            )
        prompt = (body.prompt or "").strip() or None
        hotwords = (body.hotwords or "").strip() or None
        for label, value in (("Prompt", prompt), ("Hotwords", hotwords)):
            if value and len(value) > settings.max_prompt_chars:
                raise HTTPException(
                    status_code=400,
                    detail=f"{label} excede {settings.max_prompt_chars} caracteres",
                )
        try:
            job = manager.submit(
                media_id,
                model=model,
                language=None if language == "auto" else language,
                task=body.task,
                prompt=prompt,
                hotwords=hotwords,
                vad=body.vad,
                timestamps=body.timestamps,
            )
        except MediaNotFound:
            raise HTTPException(status_code=404, detail="Ficheiro não encontrado") from None
        except JobConflict:
            raise HTTPException(
                status_code=409, detail="Já existe uma transcrição em curso para este ficheiro"
            ) from None
        return {"job": _public_job(job)}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        if not _valid_id(job_id):
            raise HTTPException(status_code=404, detail="Trabalho não encontrado")
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Trabalho não encontrado")
        return {"job": _public_job(job)}

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict[str, Any]:
        if not _valid_id(job_id):
            raise HTTPException(status_code=404, detail="Trabalho não encontrado")
        job = manager.cancel(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Trabalho não encontrado")
        return {"job": _public_job(job)}

    def _load_transcript(job: dict[str, Any]) -> dict[str, Any]:
        if job["status"] != "done" or not job.get("output_path"):
            raise HTTPException(status_code=404, detail="Transcrição ainda não disponível")
        path = Path(job["output_path"]).resolve()
        if not path.is_relative_to(settings.transcripts_dir.resolve()) or not path.exists():
            raise HTTPException(status_code=404, detail="Ficheiro de transcrição não encontrado")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HTTPException(
                status_code=500, detail=f"Transcrição ilegível: {exc}"
            ) from exc

    @app.get("/api/jobs/{job_id}/transcript")
    def get_transcript(job_id: str) -> dict[str, Any]:
        if not _valid_id(job_id):
            raise HTTPException(status_code=404, detail="Trabalho não encontrado")
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Trabalho não encontrado")
        return _load_transcript(job)

    @app.get("/api/jobs/{job_id}/export/{fmt}")
    def export_transcript(job_id: str, fmt: str, timestamps: bool = True) -> Response:
        if not _valid_id(job_id):
            raise HTTPException(status_code=404, detail="Trabalho não encontrado")
        if fmt not in EXPORT_FORMATS:
            raise HTTPException(
                status_code=400,
                detail=f"Formato inválido. Formatos: {', '.join(EXPORT_FORMATS)}",
            )
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Trabalho não encontrado")
        transcript = _load_transcript(job)
        content = export_content(transcript, fmt, timestamps=timestamps)
        media = db.get_media(job["media_id"])
        base = _slugify(media["original_name"] if media else transcript.get("filename", "transcricao"))
        filename = f"{base}.{fmt}"
        headers = {
            "Content-Disposition": (
                f"attachment; filename=\"{filename}\"; "
                f"filename*=UTF-8''{quote(filename)}"
            )
        }
        return Response(content=content, media_type=MEDIA_TYPES[fmt], headers=headers)

    return app


def _public_media(media: dict[str, Any], db: Database) -> dict[str, Any]:
    jobs = [_public_job(j) for j in db.list_jobs(media["id"])]
    return {
        **media,
        "jobs": jobs,
        "active_job": next(
            (j for j in jobs if j["status"] in ("queued", "processing")), None
        ),
    }
