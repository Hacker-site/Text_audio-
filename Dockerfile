FROM python:3.12-slim

ARG LOCAL_STT=false
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/app/data HF_HOME=/app/data/models

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-local-stt.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$LOCAL_STT" = "true" ]; then pip install --no-cache-dir -r requirements-local-stt.txt; fi

COPY . .
RUN useradd --create-home --uid 10001 app && mkdir -p /app/data && chown -R app:app /app/data
VOLUME ["/app/data"]
# Start as root only to make a mounted disk writable, then drop to the unprivileged user.
# Group 101 allows reading files from a local Telegram Bot API server.
CMD ["sh", "-c", "chown -R app:app /app/data && exec setpriv --reuid=10001 --regid=10001 --groups=101 python bot.py"]
