"""Configuração do serviço, lida do ambiente com valores por omissão sensatos."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

SUPPORTED_MODELS = [
    "tiny",
    "base",
    "small",
    "medium",
    "large-v2",
    "large-v3",
    "turbo",
    "distil-large-v3",
]

SUPPORTED_LANGUAGES = [
    "auto",
    "pt",
    "en",
    "es",
    "fr",
    "de",
    "it",
    "gl",
    "ca",
]

EXPORT_FORMATS = ["md", "txt", "srt", "vtt", "csv", "json"]

AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma", ".opus"}
VIDEO_EXTENSIONS = {
    ".mp4", ".avi", ".mov", ".mkv", ".webm", ".flv", ".wmv", ".mpeg", ".mpg", ".m4v",
}
ALLOWED_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} deve ser um número inteiro (recebido: {raw!r})") from exc


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    host: str = "127.0.0.1"
    port: int = 5002
    max_upload_mb: int = 4096
    default_model: str = "large-v3"
    device: str = "auto"
    compute_type: str = "auto"
    cpu_threads: int = 0
    model_cache_dir: Path | None = None
    max_prompt_chars: int = 2000

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def transcripts_dir(self) -> Path:
        return self.data_dir / "transcripts"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "whisper.db"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.uploads_dir, self.transcripts_dir):
            path.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.environ.get("WHISPER_DATA_DIR") or PROJECT_ROOT / "data")
        cache_dir_raw = os.environ.get("WHISPER_MODEL_CACHE_DIR", "").strip()
        return cls(
            data_dir=data_dir.expanduser().resolve(),
            host=os.environ.get("WHISPER_HOST", "127.0.0.1"),
            port=_env_int("WHISPER_PORT", 5002),
            max_upload_mb=_env_int("WHISPER_MAX_UPLOAD_MB", 4096),
            default_model=os.environ.get("WHISPER_DEFAULT_MODEL", "large-v3"),
            device=os.environ.get("WHISPER_DEVICE", "auto"),
            compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", "auto"),
            cpu_threads=_env_int("WHISPER_THREADS", 0),
            model_cache_dir=Path(cache_dir_raw).expanduser().resolve() if cache_dir_raw else None,
        )
