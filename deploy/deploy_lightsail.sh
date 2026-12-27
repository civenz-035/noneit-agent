#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${APP_DIR:-$SCRIPT_DIR}"
SERVICE_NAME="${SERVICE_NAME:-noneit-agent}"
UNIT_SRC="$APP_DIR/deploy/${SERVICE_NAME}.service"
UNIT_DST="/etc/systemd/system/${SERVICE_NAME}.service"

cd "$APP_DIR"

# Bash reads this script while running it, so a pull that changes the script
# itself corrupts execution (new blocks get skipped). Re-exec when that happens.
_self_before="$(sha1sum "$0" 2>/dev/null | cut -d' ' -f1 || true)"
git pull --ff-only
_self_after="$(sha1sum "$0" 2>/dev/null | cut -d' ' -f1 || true)"
if [ -n "$_self_before" ] && [ "$_self_before" != "$_self_after" ]; then
    echo "deploy script changed by pull — re-executing"
    exec bash "$0" "$@"
fi

# Find the correct python binary in .venv (linux may have python3, not python)
if [ -x ".venv/bin/python" ]; then
    VENV_PY=".venv/bin/python"
elif [ -x ".venv/bin/python3" ]; then
    VENV_PY=".venv/bin/python3"
else
    rm -rf .venv
    python3 -m venv .venv
    VENV_PY=".venv/bin/python3"
fi

if ! "$VENV_PY" -m pip --version >/dev/null 2>&1; then
    "$VENV_PY" -m ensurepip --upgrade || "$VENV_PY" -m pip install --upgrade pip
fi

"$VENV_PY" -m pip install --upgrade pip
"$VENV_PY" -m pip install -r requirements.txt
if [ -f requirements-dev.txt ]; then
    "$VENV_PY" -m pip install -r requirements-dev.txt
fi

if [ ! -f ".env" ]; then
    cp .env.example .env
    echo "Created .env from .env.example — set PAR_API_TOKEN and APP_HOST before starting!"
fi

# Guard: duplicate keys and trailing commas silently break systemd EnvironmentFile.
dupes="$(grep -E '^[A-Za-z_][A-Za-z0-9_]*=' .env | cut -d= -f1 | sort | uniq -d || true)"
if [ -n "$dupes" ]; then
    echo "WARNING duplicate keys in .env: $(echo "$dupes" | tr '\n' ' ')"
fi
if grep -nE '^[A-Za-z_][A-Za-z0-9_]*=.*,[[:space:]]*$' .env; then
    echo "WARNING values above end with a comma — check .env"
fi

# systemd ignores `export KEY=value` lines, so merge .env + the SSOT vault into
# a systemd-safe file (0600) and load it last. Secrets still live in one place.
ENV_SECRET="${ENV_SECRET:-$HOME/.env.secret}"
RUNTIME_ENV="$APP_DIR/.runtime.env"
bash "$APP_DIR/deploy/make_systemd_env.sh" "$RUNTIME_ENV" "$APP_DIR/.env" "$ENV_SECRET"

mkdir -p data

"$VENV_PY" -m pytest -q

if ! command -v systemctl >/dev/null 2>&1; then
    echo "systemctl not available — start manually:"
    echo "  $VENV_PY -m uvicorn app.main:app --host \${APP_HOST} --port \${APP_PORT}"
    exit 0
fi

if [ ! -f "$UNIT_SRC" ]; then
    echo "Missing unit template: $UNIT_SRC"
    exit 1
fi

UNIT_RENDERED="$(mktemp)"
trap 'rm -f "$UNIT_RENDERED"' EXIT
sed "s#/home/ubuntu/noneit-agent#${APP_DIR}#g" "$UNIT_SRC" > "$UNIT_RENDERED"

if ! cmp -s "$UNIT_RENDERED" "$UNIT_DST"; then
    echo "Installing unit -> $UNIT_DST"
    sudo install -m 644 "$UNIT_RENDERED" "$UNIT_DST"
    sudo systemctl daemon-reload
fi

# Load the merged env file last (drop-in names sort after the unit's own
# EnvironmentFile= lines, so these values win).
DROPIN_DIR="/etc/systemd/system/${SERVICE_NAME}.service.d"
DROPIN="$DROPIN_DIR/zz-runtime-env.conf"
sudo install -d -m 755 "$DROPIN_DIR"
printf '[Service]\nEnvironmentFile=-%s\n' "$RUNTIME_ENV" | sudo tee "$DROPIN" >/dev/null
sudo chmod 644 "$DROPIN"
sudo systemctl daemon-reload

sudo systemctl enable "$SERVICE_NAME" >/dev/null 2>&1 || true
sudo systemctl restart "$SERVICE_NAME"
sleep 2
sudo systemctl --no-pager --full status "$SERVICE_NAME" | head -15

if command -v curl >/dev/null 2>&1; then
    host="$(grep -E '^APP_HOST=' .env | tail -1 | cut -d= -f2 | tr -d ' \r')"
    port="$(grep -E '^APP_PORT=' .env | tail -1 | cut -d= -f2 | tr -d ' \r')"
    [ -n "$host" ] || host="127.0.0.1"
    [ -n "$port" ] || port="8100"
    echo "Health check: http://${host}:${port}/api/health"
    curl -s -m 5 "http://${host}:${port}/api/health" || echo "health check failed"
    echo
fi
