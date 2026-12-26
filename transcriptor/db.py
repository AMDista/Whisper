"""Persistência em SQLite: ficheiros de media e trabalhos de transcrição."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS media (
    id TEXT PRIMARY KEY,
    original_name TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    duration REAL,
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_media_sha ON media(sha256);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'queued',
    progress REAL NOT NULL DEFAULT 0,
    model TEXT NOT NULL,
    language TEXT,
    task TEXT NOT NULL DEFAULT 'transcribe',
    prompt TEXT,
    hotwords TEXT,
    vad INTEGER NOT NULL DEFAULT 1,
    timestamps INTEGER NOT NULL DEFAULT 1,
    error TEXT,
    detected_language TEXT,
    language_probability REAL,
    audio_duration REAL,
    segments_count INTEGER,
    word_count INTEGER,
    output_path TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_media ON jobs(media_id, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, created_at);
"""

JOB_FIELDS = {
    "status",
    "progress",
    "model",
    "language",
    "task",
    "prompt",
    "hotwords",
    "vad",
    "timestamps",
    "error",
    "detected_language",
    "language_probability",
    "audio_duration",
    "segments_count",
    "word_count",
    "output_path",
    "started_at",
    "finished_at",
}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)

    # -- media ---------------------------------------------------------

    def insert_media(
        self,
        media_id: str,
        original_name: str,
        stored_path: str,
        size: int,
        sha256: str,
        duration: float | None = None,
    ) -> dict[str, Any]:
        row = {
            "id": media_id,
            "original_name": original_name,
            "stored_path": stored_path,
            "size": size,
            "sha256": sha256,
            "duration": duration,
            "created_at": utcnow(),
        }
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO media (id, original_name, stored_path, size, sha256, duration, created_at)
                   VALUES (:id, :original_name, :stored_path, :size, :sha256, :duration, :created_at)""",
                row,
            )
        return row

    def get_media(self, media_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
        return dict(row) if row else None

    def find_media_by_sha(self, sha256: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM media WHERE sha256 = ?", (sha256,)).fetchone()
        return dict(row) if row else None

    def set_media_duration(self, media_id: str, duration: float | None) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE media SET duration = ? WHERE id = ?", (duration, media_id))

    def list_media(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM media ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def delete_media(self, media_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM media WHERE id = ?", (media_id,))
        return cur.rowcount > 0

    # -- jobs ----------------------------------------------------------

    def insert_job(
        self,
        job_id: str,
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
        row = {
            "id": job_id,
            "media_id": media_id,
            "status": "queued",
            "progress": 0.0,
            "model": model,
            "language": language,
            "task": task,
            "prompt": prompt,
            "hotwords": hotwords,
            "vad": int(vad),
            "timestamps": int(timestamps),
            "created_at": utcnow(),
        }
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO jobs (id, media_id, status, progress, model, language, task,
                                     prompt, hotwords, vad, timestamps, created_at)
                   VALUES (:id, :media_id, :status, :progress, :model, :language, :task,
                           :prompt, :hotwords, :vad, :timestamps, :created_at)""",
                row,
            )
        return self.get_job(job_id)  # type: ignore[return-value]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    def list_jobs(self, media_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if media_id is None:
                rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE media_id = ? ORDER BY created_at DESC", (media_id,)
                ).fetchall()
        return [dict(r) for r in rows]

    def active_job(self, media_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """SELECT * FROM jobs WHERE media_id = ? AND status IN ('queued', 'processing')
                   ORDER BY created_at DESC LIMIT 1""",
                (media_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_job(self, job_id: str, **fields: Any) -> bool:
        unknown = set(fields) - JOB_FIELDS
        if unknown:
            raise ValueError(f"Campos desconhecidos: {sorted(unknown)}")
        if not fields:
            return False
        assignments = ", ".join(f"{name} = :{name}" for name in fields)
        params = {"id": job_id, **fields}
        with self.connect() as conn:
            cur = conn.execute(f"UPDATE jobs SET {assignments} WHERE id = :id", params)
        return cur.rowcount > 0

    def claim_next_queued(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id FROM jobs WHERE status = 'queued' ORDER BY created_at LIMIT 1"
            ).fetchone()
            if not row:
                return None
            job_id = row["id"]
            conn.execute(
                """UPDATE jobs SET status = 'processing', progress = 0, started_at = ?,
                          error = NULL, finished_at = NULL
                   WHERE id = ? AND status = 'queued'""",
                (utcnow(), job_id),
            )
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(job) if job else None

    def reset_interrupted(self) -> int:
        """Trabalhos que estavam a correr quando o processo morreu voltam à fila."""
        with self.connect() as conn:
            cur = conn.execute(
                """UPDATE jobs SET status = 'queued', progress = 0, started_at = NULL
                   WHERE status = 'processing'"""
            )
        return cur.rowcount
