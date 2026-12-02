#!/bin/sh
# Start script for the public image.
# 1. If the database file is missing (a fresh start on Render's free plan), restore it from the bucket.
# 2. Run the server under Litestream, which copies every change to the bucket until the server stops.
# If no bucket is configured, run the server alone (data is then lost on every restart: only for a quick test).
set -e

DB="${MESSENGER_DB_PATH:-/data/messenger.db}"
PORT="${PORT:-8000}"

if [ -n "$S3_BUCKET" ] && [ -n "$AWS_ENDPOINT_URL_S3" ] && [ -n "$AWS_ACCESS_KEY_ID" ] && [ -n "$AWS_SECRET_ACCESS_KEY" ]; then
    export AWS_REGION="${AWS_REGION:-us-east-2}"
    export LITESTREAM_PREFIX="${LITESTREAM_PREFIX:-db-backup}"   # folder inside the bucket
    echo "[start] restoring the database from the bucket (if a backup exists)"
    litestream restore -config /app/litestream.yml -if-db-not-exists -if-replica-exists "$DB"
    echo "[start] server + continuous backup"
    exec litestream replicate -config /app/litestream.yml \
        -exec "python -m uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT"
else
    echo "[start] WARNING: no bucket settings, so NO backup: accounts are lost on every restart"
    exec python -m uvicorn backend.app.main:app --host 0.0.0.0 --port "$PORT"
fi
