#!/bin/sh
set -eu

storage_root="${STORAGE_ROOT:-/app/storage}"
mkdir -p "$storage_root/uploads" "$storage_root/processed" "$storage_root/reports"

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  attempt=1
  max_attempts="${MIGRATION_MAX_ATTEMPTS:-15}"
  until alembic upgrade head; do
    if [ "$attempt" -ge "$max_attempts" ]; then
      echo "Database migrations failed after ${attempt} attempts" >&2
      exit 1
    fi
    echo "Waiting for database (attempt ${attempt}/${max_attempts})..." >&2
    attempt=$((attempt + 1))
    sleep 2
  done
fi

exec uvicorn backend.main:app \
  --host "${API_HOST:-0.0.0.0}" \
  --port "${API_PORT:-8000}" \
  --no-access-log \
  --proxy-headers
