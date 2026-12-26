"""Motor de transcrição (faster-whisper / CTranslate2) com cache de modelos."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)


class CancelledError(Exception):
    """Levantada quando o utilizador cancela um trabalho em curso."""


class EngineError(RuntimeError):
    """Erro de arranque ou de execução do motor."""


@dataclass
class TranscriptResult:
    language: str
    language_probability: float | None
    duration: float
    segments: list[dict[str, Any]] = field(default_factory=list)


class FasterWhisperEngine:
    """Carrega modelos faster-whisper e transcreve com VAD e prompt inicial."""

    def __init__(
        self,
        device: str = "auto",
        compute_type: str = "auto",
        cpu_threads: int = 0,
        model_cache_dir: Path | None = None,
        max_cached_models: int = 2,
    ):
        self.device = self._resolve_device(device)
        self.compute_type = self._resolve_compute_type(compute_type, self.device)
        self.cpu_threads = cpu_threads
        self.model_cache_dir = Path(model_cache_dir) if model_cache_dir else None
        self.max_cached_models = max(1, max_cached_models)
        self._models: dict[str, Any] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _resolve_device(device: str) -> str:
        if device and device != "auto":
            return device
        try:
            import ctranslate2

            return "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:  # pragma: no cover - ambiente sem ctranslate2
            return "cpu"

    @staticmethod
    def _resolve_compute_type(compute_type: str, device: str) -> str:
        if compute_type and compute_type != "auto":
            return compute_type
        return "float16" if device == "cuda" else "int8"

    def _load_model(self, model_name: str) -> Any:
        with self._lock:
            cached = self._models.get(model_name)
            if cached is not None:
                return cached
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise EngineError(
                    "faster-whisper não está instalado. Corra: pip install -r requirements.txt"
                ) from exc
            logger.info("A carregar modelo %s (%s, %s)", model_name, self.device, self.compute_type)
            kwargs: dict[str, Any] = {
                "device": self.device,
                "compute_type": self.compute_type,
            }
            if self.cpu_threads:
                kwargs["cpu_threads"] = self.cpu_threads
            if self.model_cache_dir:
                kwargs["download_root"] = str(self.model_cache_dir)
            try:
                model = WhisperModel(model_name, **kwargs)
            except Exception as exc:
                raise EngineError(f"Não foi possível carregar o modelo {model_name}: {exc}") from exc
            # Libertar o modelo mais antigo quando o cache enche.
            while len(self._models) >= self.max_cached_models:
                oldest = next(iter(self._models))
                self._models.pop(oldest, None)
            self._models[model_name] = model
            return model

    def transcribe(
        self,
        audio_path: str | Path,
        *,
        model: str,
        language: str | None = None,
        task: str = "transcribe",
        prompt: str | None = None,
        hotwords: str | None = None,
        vad: bool = True,
        on_progress: Callable[[float], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> TranscriptResult:
        model_obj = self._load_model(model)
        kwargs: dict[str, Any] = {
            "language": language or None,
            "task": task,
            "beam_size": 5,
            "vad_filter": bool(vad),
            "condition_on_previous_text": False,
            "temperature": [0.0, 0.2, 0.4, 0.6, 0.8, 1.0],
            "initial_prompt": prompt or None,
            "hotwords": hotwords or None,
        }
        if vad:
            kwargs["vad_parameters"] = {"min_silence_duration_ms": 500}

        try:
            segment_iter, info = model_obj.transcribe(str(audio_path), **kwargs)
        except Exception as exc:
            raise EngineError(f"Falha ao iniciar a transcrição: {exc}") from exc

        duration = float(getattr(info, "duration", 0) or 0)
        segments: list[dict[str, Any]] = []
        last_progress = 0.0
        for segment in segment_iter:
            if should_cancel and should_cancel():
                raise CancelledError()
            text = (segment.text or "").strip()
            if text:
                segments.append(
                    {
                        "start": round(float(segment.start), 2),
                        "end": round(float(segment.end), 2),
                        "text": text,
                    }
                )
            if on_progress is not None:
                fraction = min(float(segment.end) / duration, 1.0) if duration > 0 else 0.0
                if fraction >= last_progress + 0.01:
                    last_progress = fraction
                    on_progress(fraction)

        if on_progress is not None:
            on_progress(1.0)
        return TranscriptResult(
            language=getattr(info, "language", None) or (language or "?"),
            language_probability=getattr(info, "language_probability", None),
            duration=duration,
            segments=segments,
        )
