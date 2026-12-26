import time
from pathlib import Path

from fastapi.testclient import TestClient

from transcriptor.config import Settings
from transcriptor.main import create_app

from conftest import FakeEngine, upload, wait_for_job


def test_health(client):
    data = client.get("/api/health").json()
    assert data["status"] == "ok"
    assert "large-v3" in data["models"]
    assert "pt" in data["languages"]
    assert set(data["formats"]) == {"md", "txt", "srt", "vtt", "csv", "json"}


def test_upload_and_duplicate(client):
    first = upload(client, "entrevista.mp3", b"audio A")
    assert first.status_code == 201
    media = first.json()
    assert media["original_name"] == "entrevista.mp3"
    assert media["duplicate"] is False
    assert media["duration"] is None

    second = upload(client, "outro_nome.mp3", b"audio A")
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["id"] == media["id"]

    listed = client.get("/api/media").json()["media"]
    assert len(listed) == 1


def test_upload_rejects_bad_extension(client):
    response = upload(client, "notas.txt", b"texto")
    assert response.status_code == 400
    assert "Formato não suportado" in response.json()["detail"]


def test_upload_rejects_empty_file(client):
    response = upload(client, "vazio.mp3", b"")
    assert response.status_code == 400


def test_upload_enforces_size_limit(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", max_upload_mb=1)
    app = create_app(settings=settings, engine=FakeEngine())
    with TestClient(app) as client:
        response = upload(client, "grande.mp3", b"x" * (1024 * 1024 + 10))
        assert response.status_code == 413


def test_transcribe_and_export(client, engine):
    media = upload(client).json()
    response = client.post(
        f"/api/media/{media['id']}/transcribe",
        json={
            "model": "small",
            "language": "pt",
            "prompt": "Sociedade Filarmónica Figueirense",
            "hotwords": "Figueira da Foz",
            "vad": True,
            "timestamps": True,
        },
    )
    assert response.status_code == 202
    job_id = response.json()["job"]["id"]
    job = wait_for_job(client, job_id)
    assert job["status"] == "done"
    assert job["progress"] == 1.0
    assert job["word_count"] == 7
    assert job["segments_count"] == 2
    assert job["has_transcript"] is True
    assert set(job["formats"]) == {"md", "txt", "srt", "vtt", "csv", "json"}

    call = engine.calls[-1]
    assert call["model"] == "small"
    assert call["language"] == "pt"
    assert call["prompt"] == "Sociedade Filarmónica Figueirense"
    assert call["hotwords"] == "Figueira da Foz"
    assert call["vad"] is True
    assert Path(call["audio_path"]).exists()

    transcript = client.get(f"/api/jobs/{job_id}/transcript").json()
    assert transcript["language"] == "pt"
    assert len(transcript["segments"]) == 2

    md = client.get(f"/api/jobs/{job_id}/export/md")
    assert md.status_code == 200
    assert "text/markdown" in md.headers["content-type"]
    assert "attachment;" in md.headers["content-disposition"]
    assert "**[00:00:00]** Boa tarde." in md.text
    assert "Figueira da Foz" in md.text

    md_plain = client.get(f"/api/jobs/{job_id}/export/md?timestamps=0").text
    assert "**[00:00:00]**" not in md_plain

    srt = client.get(f"/api/jobs/{job_id}/export/srt").text
    assert "00:00:00,000 --> 00:00:02,000" in srt
    assert client.get(f"/api/jobs/{job_id}/export/vtt").text.startswith("WEBVTT")
    assert "start,end,start_time,end_time,text" in client.get(
        f"/api/jobs/{job_id}/export/csv"
    ).text
    assert client.get(f"/api/jobs/{job_id}/export/json").json()["model"] == "small"


def test_auto_language_passes_none(client, engine):
    media = upload(client).json()
    job_id = client.post(f"/api/media/{media['id']}/transcribe", json={}).json()["job"]["id"]
    job = wait_for_job(client, job_id)
    assert job["status"] == "done"
    assert engine.calls[-1]["language"] is None
    assert engine.calls[-1]["model"] == "large-v3"


def test_invalid_options(client):
    media = upload(client).json()
    url = f"/api/media/{media['id']}/transcribe"
    assert client.post(url, json={"model": "nao-existe"}).status_code == 400
    assert client.post(url, json={"language": "xx"}).status_code == 400
    assert client.post(url, json={"prompt": "a" * 2001}).status_code == 400
    unknown_media = "0" * 32
    assert client.post(f"/api/media/{unknown_media}/transcribe", json={}).status_code == 404


def test_conflict_and_cancel(settings):
    engine = FakeEngine(delay=0.03)
    app = create_app(settings=settings, engine=engine)
    with TestClient(app) as client:
        media = upload(client).json()
        url = f"/api/media/{media['id']}/transcribe"
        first = client.post(url, json={})
        assert first.status_code == 202
        job_id = first.json()["job"]["id"]

        conflict = client.post(url, json={})
        assert conflict.status_code == 409

        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            job = client.get(f"/api/jobs/{job_id}").json()["job"]
            if job["status"] == "processing":
                break
            time.sleep(0.02)
        assert job["status"] == "processing"

        cancelled = client.post(f"/api/jobs/{job_id}/cancel").json()["job"]
        assert cancelled["status"] in ("processing", "cancelled")
        job = wait_for_job(client, job_id)
        assert job["status"] == "cancelled"

        retried = client.post(url, json={})
        assert retried.status_code == 202
        wait_for_job(client, retried.json()["job"]["id"], timeout=10)


def test_error_job_reports_message(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    engine = FakeEngine(error="sonda de erro")
    app = create_app(settings=settings, engine=engine)
    with TestClient(app) as client:
        media = upload(client).json()
        job_id = client.post(
            f"/api/media/{media['id']}/transcribe", json={}
        ).json()["job"]["id"]
        job = wait_for_job(client, job_id)
        assert job["status"] == "error"
        assert "sonda de erro" in job["error"]


def test_delete_media_removes_files(client, settings, engine):
    media = upload(client).json()
    job_id = client.post(
        f"/api/media/{media['id']}/transcribe", json={}
    ).json()["job"]["id"]
    job = wait_for_job(client, job_id)
    assert job["status"] == "done"
    transcript_path = Path(job["output_path"])
    assert transcript_path.exists()

    response = client.delete(f"/api/media/{media['id']}")
    assert response.status_code == 200
    assert not transcript_path.exists()
    assert not (settings.uploads_dir / media["id"]).exists()
    assert client.get("/api/media").json()["media"] == []


def test_invalid_ids_and_traversal(client):
    for path in [
        "/api/jobs/..%2F..%2Fetc%2Fpasswd",
        "/api/jobs/nao-e-id/export/md",
        "/api/jobs/" + "f" * 32 + "/export/md",
        "/api/jobs/" + "f" * 32 + "/transcript",
    ]:
        assert client.get(path).status_code == 404
    assert client.delete("/api/media/..%2F..%2Fetc").status_code == 404
    media = upload(client).json()
    assert client.get(f"/api/jobs/{media['id']}/export/exe").status_code == 400


def test_export_rejects_unknown_format(client):
    media = upload(client).json()
    job_id = client.post(
        f"/api/media/{media['id']}/transcribe", json={}
    ).json()["job"]["id"]
    wait_for_job(client, job_id)
    response = client.get(f"/api/jobs/{job_id}/export/docx")
    assert response.status_code == 400


def test_file_listing_includes_active_job(settings):
    engine = FakeEngine(delay=0.03)
    app = create_app(settings=settings, engine=engine)
    with TestClient(app) as client:
        media = upload(client).json()
        job_id = client.post(
            f"/api/media/{media['id']}/transcribe", json={}
        ).json()["job"]["id"]
        listed = client.get("/api/media").json()["media"][0]
        assert listed["active_job"] is not None
        assert listed["active_job"]["id"] == job_id
        client.post(f"/api/jobs/{job_id}/cancel")
        wait_for_job(client, job_id)
        listed = client.get("/api/media").json()["media"][0]
        assert listed["active_job"] is None
        assert listed["jobs"][0]["status"] == "cancelled"
