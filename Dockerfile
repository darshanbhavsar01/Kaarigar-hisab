FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# Litestream streams the SQLite file to Cloud Storage (only used when LITESTREAM_BUCKET is set).
# TARGETARCH is filled in by BuildKit (amd64 or arm64, e.g. Apple Silicon); the default
# covers older builders that do not set it.
ARG TARGETARCH=amd64
ADD https://github.com/benbjohnson/litestream/releases/download/v0.3.13/litestream-v0.3.13-linux-${TARGETARCH}.deb /tmp/litestream.deb
RUN dpkg -i /tmp/litestream.deb && rm /tmp/litestream.deb

# Install dependencies first so code changes don't invalidate this layer.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py && pip install . && rm -rf app

# Only the app package and deploy scripts are copied; built CSS is committed in app/static.
COPY app/ ./app/
COPY deploy/ ./deploy/

RUN useradd --create-home --uid 1000 appuser && mkdir -p /srv/data && chown appuser /srv/data \
    && sed -i 's/\r$//' /srv/deploy/run.sh && chmod +x /srv/deploy/run.sh
USER appuser

ENV APP_ENV=prod \
    DATABASE_URL=sqlite:////srv/data/kaarigar.db \
    TTS_CACHE_DIR=/tmp/tts_cache

CMD ["/srv/deploy/run.sh"]
