#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "========================================"
echo "  NoneIT Agent - One-Click Installer"
echo "========================================"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 (3.10+) is required."
  exit 1
fi

python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "[ERROR] Python 3.10 or newer is required."
  python3 --version
  exit 1
}

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/3] Creating virtual environment (.venv)..."
  python3 -m venv .venv
else
  echo "[1/3] Virtual environment already exists."
fi

echo "[2/3] Installing Python dependencies..."
.venv/bin/python -m pip install --upgrade pip --quiet
.venv/bin/python -m pip install -r requirements.txt

if [ ! -f ".env" ]; then
  echo "[3/3] Creating .env from .env.example..."
  cp .env.example .env
else
  echo "[3/3] .env already exists (keeping your settings)."
fi

chmod +x start.sh install.sh
echo ""
echo "[OK] Installation complete!"
echo "     Run ./start.sh to launch NoneIT Agent."
