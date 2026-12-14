FROM python:3.11-slim

WORKDIR /app

# System packages: tesseract-ocr for scanned PDFs, ffmpeg for audio/video
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr ffmpeg && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY frontend/ ./frontend/
COPY eval/ ./eval/

RUN mkdir -p /app/data /app/.cache && chmod -R 777 /app/data /app/.cache

ENV DATA_DIR=/app/data \
    HF_HOME=/app/.cache \
    TORCH_HOME=/app/.cache \
    XDG_CACHE_HOME=/app/.cache

EXPOSE 8000 7860

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
