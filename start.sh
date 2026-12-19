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

# Function to check if port is in use
is_port_in_use() {
  local port="$1"
  if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "win32" || "$OSTYPE" == "cygwin" ]]; then
    # Windows: netstat with grep (compatible with both Git Bash and WSL)
    if netstat -ano 2>&1 | grep -E ":${port}.*LISTEN" >/dev/null 2>&1; then
      return 0  # port is in use
    else
      return 1  # port is available
    fi
  else
    # Unix: ss or netstat
    if (ss -tuln 2>/dev/null || netstat -tuln 2>/dev/null) | grep -q ":${port} "; then
      return 0  # port is in use
    else
      return 1  # port is available
    fi
  fi
}

# Find available port
PORT=$BASE_PORT
ATTEMPTS=0
MAX_ATTEMPTS=10

while is_port_in_use "$PORT"; do
  echo "[INFO] Port ${PORT} already in use, trying next port..."
  PORT=$((PORT + 1))
  ATTEMPTS=$((ATTEMPTS + 1))
  if [ "$ATTEMPTS" -ge "$MAX_ATTEMPTS" ]; then
    echo "[ERROR] Could not find an available port after ${MAX_ATTEMPTS} attempts."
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
