"""Exportação de transcrições canónicas para Markdown, texto, SRT, VTT, CSV e JSON."""

from __future__ import annotations

import csv
import io
import json
from typing import Any, Callable

MEDIA_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "srt": "application/x-subrip; charset=utf-8",
    "vtt": "text/vtt; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json; charset=utf-8",
}


def format_clock(seconds: float) -> str:
    total = int(round(max(0.0, float(seconds))))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _split_ms(seconds: float) -> tuple[int, int, int, int]:
    total_ms = int(round(max(0.0, float(seconds)) * 1000))
    hours, total_ms = divmod(total_ms, 3_600_000)
    minutes, total_ms = divmod(total_ms, 60_000)
    secs, millis = divmod(total_ms, 1000)
    return hours, minutes, secs, millis


def format_srt_time(seconds: float) -> str:
    h, m, s, ms = _split_ms(seconds)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def format_vtt_time(seconds: float) -> str:
    h, m, s, ms = _split_ms(seconds)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def group_segments(
    segments: list[dict[str, Any]],
    *,
    max_gap: float = 2.0,
    max_block: float = 90.0,
) -> list[list[dict[str, Any]]]:
    """Agrupa segmentos em blocos, cortando em pausas longas ou blocos longos."""
    blocks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for seg in segments:
        if current and (
            seg["start"] - current[-1]["end"] >= max_gap
            or seg["end"] - current[0]["start"] >= max_block
        ):
            blocks.append(current)
            current = []
        current.append(seg)
    if current:
        blocks.append(current)
    return blocks


def _segments(transcript: dict[str, Any]) -> list[dict[str, Any]]:
    return transcript.get("segments") or []


def _language_label(transcript: dict[str, Any]) -> str:
    language = transcript.get("language") or "—"
    probability = transcript.get("language_probability")
    if isinstance(probability, (int, float)):
        return f"{language} ({probability:.0%})"
    return str(language)


def _header_meta(transcript: dict[str, Any]) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    if transcript.get("filename"):
        rows.append(("Ficheiro", str(transcript["filename"])))
    if transcript.get("model"):
        rows.append(("Modelo", str(transcript["model"])))
    rows.append(("Idioma", _language_label(transcript)))
    if transcript.get("duration"):
        rows.append(("Duração do áudio", format_clock(transcript["duration"])))
    if transcript.get("created_at"):
        rows.append(("Gerado em", str(transcript["created_at"])))
    return rows


def to_markdown(transcript: dict[str, Any], *, timestamps: bool = True) -> str:
    title = transcript.get("title") or transcript.get("filename") or "Transcrição"
    lines: list[str] = [f"# Transcrição — {title}", ""]
    for key, value in _header_meta(transcript):
        lines.append(f"- **{key}**: {value}")
    lines += ["", "---", ""]

    segments = _segments(transcript)
    if not segments:
        lines.append("*(sem fala reconhecida)*")
    for block in group_segments(segments):
        if timestamps:
            lines.append(f"**[{format_clock(block[0]['start'])}]** {block[0]['text']}")
        else:
            lines.append(block[0]["text"])
        lines.append("")
        for seg in block[1:]:
            lines.append(seg["text"])
            lines.append("")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def to_txt(transcript: dict[str, Any], *, timestamps: bool = True) -> str:
    segments = _segments(transcript)
    if timestamps:
        lines = [f"[{format_clock(s['start'])}] {s['text']}" for s in segments]
        return "\n".join(lines) + ("\n" if lines else "")
    blocks = group_segments(segments)
    paragraphs = [" ".join(s["text"] for s in block) for block in blocks]
    return "\n\n".join(paragraphs) + ("\n" if paragraphs else "")


def to_srt(transcript: dict[str, Any], *, timestamps: bool = True) -> str:
    cues = []
    for index, seg in enumerate(_segments(transcript), start=1):
        cues.append(
            f"{index}\n{format_srt_time(seg['start'])} --> {format_srt_time(seg['end'])}\n{seg['text']}\n"
        )
    return "\n".join(cues)


def to_vtt(transcript: dict[str, Any], *, timestamps: bool = True) -> str:
    cues = ["WEBVTT", ""]
    for seg in _segments(transcript):
        cues.append(f"{format_vtt_time(seg['start'])} --> {format_vtt_time(seg['end'])}")
        cues.append(seg["text"])
        cues.append("")
    return "\n".join(cues)


def to_csv(transcript: dict[str, Any], *, timestamps: bool = True) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["start", "end", "start_time", "end_time", "text"])
    for seg in _segments(transcript):
        writer.writerow(
            [
                f"{seg['start']:.2f}",
                f"{seg['end']:.2f}",
                format_clock(seg["start"]),
                format_clock(seg["end"]),
                seg["text"],
            ]
        )
    return buffer.getvalue()


def to_json(transcript: dict[str, Any], *, timestamps: bool = True) -> str:
    return json.dumps(transcript, ensure_ascii=False, indent=2) + "\n"


EXPORTERS: dict[str, Callable[..., str]] = {
    "md": to_markdown,
    "txt": to_txt,
    "srt": to_srt,
    "vtt": to_vtt,
    "csv": to_csv,
    "json": to_json,
}


def export_content(transcript: dict[str, Any], fmt: str, *, timestamps: bool = True) -> str:
    if fmt not in EXPORTERS:
        raise ValueError(f"Formato não suportado: {fmt}")
    return EXPORTERS[fmt](transcript, timestamps=timestamps)
