FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WHISPER_DATA_DIR=/data \
    WHISPER_HOST=0.0.0.0 \
    WHISPER_PORT=5002 \
    HF_HOME=/data/models

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY transcriptor ./transcriptor

VOLUME ["/data"]
EXPOSE 5002

CMD ["python", "-m", "transcriptor"]
