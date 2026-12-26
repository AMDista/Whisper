from pathlib import Path

from transcriptor.db import Database


def make_media(db: Database, media_id="a" * 32):
    return db.insert_media(
        media_id=media_id,
        original_name="x.mp3",
        stored_path="/tmp/x.mp3",
        size=10,
        sha256="hash",
    )


def test_reset_interrupted_requeues_processing(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    media = make_media(db)
    job = db.insert_job(
        "b" * 32,
        media["id"],
        model="small",
        language=None,
        task="transcribe",
        prompt=None,
        hotwords=None,
        vad=True,
        timestamps=True,
    )
    claimed = db.claim_next_queued()
    assert claimed["id"] == job["id"]
    assert claimed["status"] == "processing"

    assert db.reset_interrupted() == 1
    requeued = db.get_job(job["id"])
    assert requeued["status"] == "queued"
    assert requeued["started_at"] is None


def test_cascade_delete_jobs(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    media = make_media(db)
    db.insert_job(
        "c" * 32,
        media["id"],
        model="small",
        language="pt",
        task="transcribe",
        prompt=None,
        hotwords=None,
        vad=True,
        timestamps=True,
    )
    assert db.delete_media(media["id"]) is True
    assert db.get_job("c" * 32) is None


def test_update_job_rejects_unknown_field(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    media = make_media(db)
    db.insert_job(
        "d" * 32,
        media["id"],
        model="small",
        language=None,
        task="transcribe",
        prompt=None,
        hotwords=None,
        vad=True,
        timestamps=True,
    )
    try:
        db.update_job("d" * 32, nonexistent=1)
    except ValueError:
        pass
    else:
        raise AssertionError("campo desconhecido deveria falhar")
