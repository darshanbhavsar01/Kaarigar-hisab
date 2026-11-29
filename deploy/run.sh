#!/bin/sh
# Container entrypoint. With LITESTREAM_BUCKET set, the SQLite file is restored from
# Cloud Storage on start and streamed back continuously, so data survives restarts.
# Without it, the app simply runs (demo data is re-seeded on each start).
set -e
set -f  # no filename globbing: the "*" below must reach uvicorn literally

APP="uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips=*"

if [ -n "$LITESTREAM_BUCKET" ]; then
  litestream restore -if-replica-exists -config /srv/deploy/litestream.yml /srv/data/kaarigar.db
  exec litestream replicate -config /srv/deploy/litestream.yml -exec "$APP"
fi

# shellcheck disable=SC2086  # APP is intentionally split into words
exec $APP
