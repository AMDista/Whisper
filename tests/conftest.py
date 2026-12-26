import time

import pytest
from fastapi.testclient import TestClient

from transcriptor.config import Settings
from transcriptor.engine import CancelledError, TranscriptResult
from transcriptor.main import create_app

DEFAULT_SEGMENTS = [
    {"start": 0.0, "end": 2.0, "text": "Boa tarde."},
    {"start": 2.5, "end": 5.0, "text": "Estamos na Figueira da Foz."},
]


class FakeEngine:
    device = "cpu"
    compute_type = "int8"

    def __init__(self, segments=None, delay=0.0, error=None):
        self.segments = segments if segments is not None else DEFAULT_SEGMENTS
        self.delay = delay
        self.error = error
        self.calls = []

    def transcribe(
        self,
        audio_path,
        *,
        model,
        language=None,
        task="transcribe",
        prompt=None,
        hotwords=None,
        vad=True,
        on_progress=None,
        should_cancel=None,
    ):
        self.calls.append(
            {
                "audio_path": str(audio_path),
                "model": model,
                "language": language,
                "task": task,
                "prompt": prompt,
                "hotwords": hotwords,
                "vad": vad,
            }
        )
        if self.delay:
            for _ in range(40):
                if should_cancel and should_cancel():
                    raise CancelledError()
                time.sleep(self.delay)
                if on_progress:
                    on_progress(0.05)
        if self.error:
            raise RuntimeError(self.error)
        total = max(len(self.segments), 1)
        for index, segment in enumerate(self.segments):
            if should_cancel and should_cancel():
                raise CancelledError()
            if on_progress:
                on_progress((index + 1) / total)
        return TranscriptResult(
            language=language or "pt",
            language_probability=0.98,
            duration=6.0,
            segments=[dict(s) for s in self.segments],
        )


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", max_upload_mb=1)


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def client(settings, engine):
    app = create_app(settings=settings, engine=engine)
    with TestClient(app) as test_client:
        yield test_client


def upload(client, name="entrevista.mp3", content=b"conteudo de audio falso"):
    return client.post("/api/media", files={"file": (name, content, "audio/mpeg")})


def wait_for_job(client, job_id, timeout=5.0, statuses=("done", "error", "cancelled")):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        job = response.json()["job"]
        if job["status"] in statuses:
            return job
        time.sleep(0.05)
    raise AssertionError(f"Trabalho {job_id} não terminou em {timeout}s")
