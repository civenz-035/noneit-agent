#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

# Detect OS for venv path (Windows uses Scripts/, Unix uses bin/)
if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "win32" || "$OSTYPE" == "cygwin" ]]; then
  VENV_PYTHON=".venv/Scripts/python.exe"
else
  VENV_PYTHON=".venv/bin/python"
fi

# Run install if venv doesn't exist
if [ ! -f "$VENV_PYTHON" ]; then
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
BASE_PORT="${APP_PORT:-8000}"

# Function to check if port is available
is_port_available() {
  if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "win32" || "$OSTYPE" == "cygwin" ]]; then
    # Windows: netstat
    netstat -ano | Select-String ":${1}.*LISTENING" >/dev/null 2>&1
    return $((1 - $?))  # invert: 0 = in use, 1 = available
  else
    # Unix: ss or netstat
    (ss -tuln 2>/dev/null || netstat -tuln 2>/dev/null) | grep -q ":${1} "
    return $((1 - $?))
  fi
}

# Find available port
PORT=$BASE_PORT
while is_port_available "$PORT"; do
  echo "[INFO] Port ${PORT} already in use, trying ${PORT}..."
  PORT=$((PORT + 1))
  # Limit to 10 tries
  if [ "$PORT" -gt "$((BASE_PORT + 10))" ]; then
    echo "[ERROR] Could not find an available port after 10 attempts."
    exit 1
  fi
done

URL="http://${HOST}:${PORT}/ui/"

echo "Starting NoneIT Agent at ${URL}"
if command -v open >/dev/null 2>&1; then
  (sleep 1 && open "$URL") >/dev/null 2>&1 &
elif command -v xdg-open >/dev/null 2>&1; then
  (sleep 1 && xdg-open "$URL") >/dev/null 2>&1 &
fi

echo "[INFO] Using port ${PORT} (APP_PORT=${PORT})"
exec "$VENV_PYTHON" -m uvicorn app.main:app --host "$HOST" --port "$PORT"
