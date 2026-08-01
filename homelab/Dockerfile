FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY tests ./tests

RUN useradd --create-home --uid 10001 birdhouse \
    && mkdir -p /data/incoming /data/clips /data/thumbnails \
    && chown -R birdhouse:birdhouse /data
USER birdhouse

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
