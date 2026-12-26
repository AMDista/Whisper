import json
from pathlib import Path

import pytest

from transcriptor.exporter import (
    EXPORTERS,
    export_content,
    format_clock,
    format_srt_time,
    format_vtt_time,
    group_segments,
    to_csv,
    to_markdown,
    to_srt,
    to_txt,
    to_vtt,
)

SEGMENTS = [
    {"start": 0.0, "end": 2.0, "text": "Boa tarde."},
    {"start": 2.5, "end": 5.0, "text": "Estamos na Figueira da Foz."},
    {"start": 12.0, "end": 15.5, "text": "É uma entrevista sobre filarmónicas."},
    {"start": 16.0, "end": 20.0, "text": "O maestro chegou em 2013."},
]

TRANSCRIPT = {
    "title": "entrevista_01",
    "filename": "entrevista_01.mp3",
    "model": "large-v3",
    "language": "pt",
    "language_probability": 0.97,
    "duration": 20.0,
    "created_at": "2026-12-26T10:00:00+00:00",
    "segments": SEGMENTS,
}


def test_format_clock():
    assert format_clock(0) == "00:00:00"
    assert format_clock(65.4) == "00:01:05"
    assert format_clock(3723) == "01:02:03"
    assert format_clock(-5) == "00:00:00"


def test_format_srt_and_vtt_times():
    assert format_srt_time(1.234) == "00:00:01,234"
    assert format_srt_time(3661.5) == "01:01:01,500"
    assert format_vtt_time(1.234) == "00:00:01.234"


def test_group_segments_splits_on_gap_and_length():
    blocks = group_segments(SEGMENTS, max_gap=2.0, max_block=90.0)
    assert [[s["text"] for s in block] for block in blocks] == [
        ["Boa tarde.", "Estamos na Figueira da Foz."],
        ["É uma entrevista sobre filarmónicas.", "O maestro chegou em 2013."],
    ]
    one_block = group_segments(SEGMENTS, max_gap=30.0, max_block=90.0)
    assert len(one_block) == 1


def test_markdown_with_timestamps():
    content = to_markdown(TRANSCRIPT, timestamps=True)
    assert content.startswith("# Transcrição — entrevista_01")
    assert "- **Idioma**: pt (97%)" in content
    assert "**[00:00:00]** Boa tarde." in content
    assert "**[00:00:12]** É uma entrevista sobre filarmónicas." in content
    assert "Boa tarde." in content


def test_markdown_without_timestamps():
    content = to_markdown(TRANSCRIPT, timestamps=False)
    assert "**[00:00:00]**" not in content
    assert "Boa tarde." in content


def test_txt_with_and_without_timestamps():
    with_ts = to_txt(TRANSCRIPT, timestamps=True)
    assert "[00:00:02] Estamos na Figueira da Foz." in with_ts
    without_ts = to_txt(TRANSCRIPT, timestamps=False)
    assert "[" not in without_ts
    assert "Boa tarde. Estamos na Figueira da Foz." in without_ts


def test_srt_and_vtt():
    srt = to_srt(TRANSCRIPT)
    assert "1\n00:00:00,000 --> 00:00:02,000\nBoa tarde.\n" in srt
    assert "4\n00:00:16,000 --> 00:00:20,000\nO maestro chegou em 2013." in srt
    vtt = to_vtt(TRANSCRIPT)
    assert vtt.startswith("WEBVTT")
    assert "00:00:12.000 --> 00:00:15.500" in vtt


def test_csv():
    content = to_csv(TRANSCRIPT)
    lines = content.strip().splitlines()
    assert lines[0] == "start,end,start_time,end_time,text"
    assert lines[1] == "0.00,2.00,00:00:00,00:00:02,Boa tarde."
    assert len(lines) == 5


def test_json_roundtrip():
    content = export_content(TRANSCRIPT, "json")
    assert json.loads(content) == TRANSCRIPT


def test_export_unknown_format():
    with pytest.raises(ValueError):
        export_content(TRANSCRIPT, "docx")


def test_empty_transcript_markdown():
    content = to_markdown({"segments": []})
    assert "*(sem fala reconhecida)*" in content


def test_all_declared_exporters_exist():
    assert set(EXPORTERS) == {"md", "txt", "srt", "vtt", "csv", "json"}
