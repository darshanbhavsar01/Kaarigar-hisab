FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# Install dependencies first so code changes don't invalidate this layer.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py && pip install . && rm -rf app

# Only the app package is copied; the built CSS is committed under app/static/css.
COPY app/ ./app/

RUN useradd --create-home --uid 1000 appuser && mkdir -p /srv/data && chown appuser /srv/data
USER appuser

ENV APP_ENV=prod \
    DATABASE_URL=sqlite:////srv/data/kaarigar.db \
    TTS_CACHE_DIR=/tmp/tts_cache

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
