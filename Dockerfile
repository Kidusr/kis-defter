FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-sil-abyssinica \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY scripts/ ./scripts/
RUN python scripts/download_model.py --dest /app/model

COPY kis_defter/ ./kis_defter/

ENV PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/app/data/kis_defter.db \
    WHISPER_MODEL_PATH=/app/model

# docker run -e TELEGRAM_BOT_TOKEN=... -v "$PWD/data:/app/data" kis-defter
VOLUME /app/data
CMD ["python", "-m", "kis_defter.bot"]
