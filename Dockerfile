FROM python:3.12-slim

WORKDIR /app
COPY src /app/src

ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STATE_PATH=/data/state.json

RUN mkdir -p /data

ENTRYPOINT ["python", "-m", "ps5notify"]
