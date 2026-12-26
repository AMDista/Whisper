"""Ponto de entrada: python -m transcriptor [--host HOST] [--port PORT]."""

from __future__ import annotations

import argparse

import uvicorn

from .config import Settings


def main() -> None:
    settings = Settings.from_env()
    parser = argparse.ArgumentParser(description="Whisper Transcription — servidor local")
    parser.add_argument("--host", default=settings.host, help="Interface (por omissão: %(default)s)")
    parser.add_argument("--port", type=int, default=settings.port, help="Porta (por omissão: %(default)s)")
    args = parser.parse_args()

    print("========================================")
    print("  Whisper Transcription")
    print("========================================")
    print(f"Dados:      {settings.data_dir}")
    print(f"Modelo:     {settings.default_model}")
    print(f"Interface:  http://{args.host}:{args.port}")
    print("========================================")

    uvicorn.run(
        "transcriptor.main:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
