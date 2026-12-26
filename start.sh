#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Erro: ffmpeg não está instalado (necessário para ler áudio e vídeo)." >&2
  echo "  Debian/Ubuntu: sudo apt install ffmpeg   |   Arch: sudo pacman -S ffmpeg   |   macOS: brew install ffmpeg" >&2
  exit 1
fi

if [ ! -d .venv ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --python "${WHISPER_PYTHON:-3.12}" --seed .venv
  else
    PYTHON_BIN=""
    for candidate in python3.12 python3.11 python3.10; do
      if command -v "$candidate" >/dev/null 2>&1; then
        PYTHON_BIN="$candidate"
        break
      fi
    done
    if [ -z "$PYTHON_BIN" ]; then
      echo "Erro: é necessário Python 3.10–3.12 (o faster-whisper não tem binários para 3.13+)." >&2
      echo "Instale uv (https://docs.astral.sh/uv/) ou Python 3.12 e repita." >&2
      exit 1
    fi
    "$PYTHON_BIN" -m venv .venv
  fi
fi

# shellcheck disable=SC1091
source .venv/bin/activate

DEPS_HASH="$(python -c "import hashlib; print(hashlib.sha256(open('requirements.txt','rb').read()).hexdigest())")"
if [ ! -f .venv/.deps_ok ] || [ "$(cat .venv/.deps_ok)" != "$DEPS_HASH" ]; then
  echo "A instalar dependências…"
  python -m pip install --upgrade pip >/dev/null
  python -m pip install -r requirements.txt
  echo "$DEPS_HASH" > .venv/.deps_ok
fi

exec python -m transcriptor "$@"
