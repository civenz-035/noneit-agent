#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  ./install.sh
fi

if [ ! -f ".env" ]; then
  cp .env.example .env
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

HOST="${APP_HOST:-127.0.0.1}"
PORT="${APP_PORT:-8000}"
URL="http://${HOST}:${PORT}/ui/"

echo "Starting NoneIT Agent at ${URL}"
if command -v open >/dev/null 2>&1; then
  (sleep 1 && open "$URL") >/dev/null 2>&1 &
elif command -v xdg-open >/dev/null 2>&1; then
  (sleep 1 && xdg-open "$URL") >/dev/null 2>&1 &
fi

exec .venv/bin/python -m uvicorn app.main:app --host "$HOST" --port "$PORT"
