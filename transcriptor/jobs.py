"""Fila de trabalhos: um único worker, progresso persistido e cancelamento."""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Any, Callable

from . import __version__
from .config import Settings
from .db import Database, utcnow
from .engine import CancelledError

logger = logging.getLogger(__name__)


class MediaNotFound(Exception):
    pass


class JobConflict(Exception):
    """Já existe um trabalho ativo para este ficheiro."""


class JobManager:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        engine: Any,
        on_change: Callable[[], None] | None = None,
    ):
        self.db = db
        self.settings = settings
        self.engine = engine
        self._cancel_events: dict[str, threading.Event] = {}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="whisper-worker", daemon=True)

    # -- API -----------------------------------------------------------

    def start(self) -> None:
        requeued = self.db.reset_interrupted()
        if requeued:
            logger.info("%d trabalho(s) interrompido(s) repostos na fila", requeued)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout)

    def submit(
        self,
        media_id: str,
        *,
        model: str,
        language: str | None,
        task: str,
        prompt: str | None,
        hotwords: str | None,
        vad: bool,
        timestamps: bool,
    ) -> dict[str, Any]:
        if self.db.get_media(media_id) is None:
            raise MediaNotFound(media_id)
        if self.db.active_job(media_id) is not None:
            raise JobConflict(media_id)
        import uuid

        job = self.db.insert_job(
            uuid.uuid4().hex,
            media_id,
            model=model,
            language=language,
            task=task,
            prompt=prompt,
            hotwords=hotwords,
            vad=vad,
            timestamps=timestamps,
        )
        self._wake.set()
        return job

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        job = self.db.get_job(job_id)
        if job is None:
            return None
        if job["status"] == "queued":
            self.db.update_job(job_id, status="cancelled", finished_at=utcnow())
        elif job["status"] == "processing":
            event = self._cancel_events.get(job_id)
            if event is not None:
                event.set()
        return self.db.get_job(job_id)

    def cancel_media(self, media_id: str) -> None:
        for job in self.db.list_jobs(media_id):
            if job["status"] in ("queued", "processing"):
                self.cancel(job["id"])

    def is_busy(self) -> bool:
        return self._thread.is_alive() and bool(
            [j for j in self.db.list_jobs() if j["status"] in ("queued", "processing")]
        )

    # -- worker --------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            job = self.db.claim_next_queued()
            if job is None:
                self._wake.wait(timeout=0.5)
                self._wake.clear()
                continue
            try:
                self._run(job)
            except Exception:  # pragma: no cover - proteção do worker
                logger.exception("Erro inesperado no worker")

    def _run(self, job: dict[str, Any]) -> None:
        job_id = job["id"]
        cancel_event = threading.Event()
        self._cancel_events[job_id] = cancel_event
        media = self.db.get_media(job["media_id"])
        try:
            if media is None:
                if self.db.get_job(job_id) is not None:
                    self.db.update_job(
                        job_id, status="error", error="Ficheiro eliminado", finished_at=utcnow()
                    )
                return

            logger.info(
                "A transcrever %s (job %s, modelo %s)",
                media["original_name"],
                job_id,
                job["model"],
            )

            last_saved = [-1.0]

            def on_progress(fraction: float) -> None:
                if cancel_event.is_set():
                    raise CancelledError()
                if fraction - last_saved[0] >= 0.01 or fraction >= 1.0:
                    last_saved[0] = fraction
                    self.db.update_job(job_id, progress=round(fraction, 3))

            result = self.engine.transcribe(
                media["stored_path"],
                model=job["model"],
                language=job["language"] if job["language"] not in (None, "", "auto") else None,
                task=job["task"],
                prompt=job["prompt"] or None,
                hotwords=job["hotwords"] or None,
                vad=bool(job["vad"]),
                on_progress=on_progress,
                should_cancel=cancel_event.is_set,
            )

            if cancel_event.is_set():
                raise CancelledError()
            if self.db.get_job(job_id) is None or self.db.get_media(job["media_id"]) is None:
                return  # eliminado durante a transcrição

            transcript = {
                "version": __version__,
                "id": job_id,
                "media_id": job["media_id"],
                "title": os.path.splitext(media["original_name"])[0],
                "filename": media["original_name"],
                "created_at": utcnow(),
                "model": job["model"],
                "task": job["task"],
                "language": result.language,
                "language_probability": result.language_probability,
                "duration": result.duration,
                "prompt": job["prompt"] or None,
                "hotwords": job["hotwords"] or None,
                "segments": result.segments,
            }
            self.settings.transcripts_dir.mkdir(parents=True, exist_ok=True)
            output_path = self.settings.transcripts_dir / f"{job_id}.json"
            tmp_path = output_path.with_suffix(".json.tmp")
            tmp_path.write_text(
                json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(tmp_path, output_path)

            word_count = sum(len(s["text"].split()) for s in result.segments)
            updated = self.db.update_job(
                job_id,
                status="done",
                progress=1.0,
                finished_at=utcnow(),
                output_path=str(output_path),
                detected_language=result.language,
                language_probability=result.language_probability,
                audio_duration=result.duration,
                segments_count=len(result.segments),
                word_count=word_count,
            )
            if updated:
                if media["duration"] is None and result.duration:
                    self.db.set_media_duration(media["id"], result.duration)
                logger.info(
                    "Concluído %s: %d segmentos, %d palavras",
                    media["original_name"],
                    len(result.segments),
                    word_count,
                )
        except CancelledError:
            if self.db.get_job(job_id) is not None:
                self.db.update_job(job_id, status="cancelled", finished_at=utcnow())
            logger.info("Trabalho %s cancelado", job_id)
        except Exception as exc:
            logger.exception("Falha na transcrição do trabalho %s", job_id)
            if self.db.get_job(job_id) is not None:
                self.db.update_job(
                    job_id, status="error", error=str(exc)[:500], finished_at=utcnow()
                )
        finally:
            self._cancel_events.pop(job_id, None)
