#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "========================================"
echo "  NoneIT Agent - One-Click Installer"
echo "========================================"

if [ ! -f "app/main.py" ] || [ ! -f "requirements.txt" ]; then
  echo "[0/3] NoneIT Agent source not found here - downloading from master..."
  BOOT_URL="https://github.com/civenz-035/noneit-agent/archive/refs/heads/master.tar.gz"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$BOOT_URL" | tar -xz --strip-components=1
  elif command -v wget >/dev/null 2>&1; then
    wget -qO- "$BOOT_URL" | tar -xz --strip-components=1
  else
    echo "[ERROR] curl or wget is required to download NoneIT Agent."
    exit 1
  fi
  if [ ! -f "app/main.py" ]; then
    echo "[ERROR] Download finished but app/main.py is still missing."
    exit 1
  fi
  echo "[0/3] Source ready."
  echo ""
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 (3.10+) is required."
  exit 1
fi

python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "[ERROR] Python 3.10 or newer is required."
  python3 --version
  exit 1
}

# Detect OS for venv path (Windows uses Scripts/, Unix uses bin/)
if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "win32" || "$OSTYPE" == "cygwin" ]]; then
  VENV_PYTHON=".venv/Scripts/python.exe"
else
  VENV_PYTHON=".venv/bin/python"
fi

# Remove broken venv if it has wrong structure (e.g., Linux venv on Windows)
if [ -d ".venv" ] && [ ! -f "$VENV_PYTHON" ]; then
  echo "[INFO] Removing incompatible virtual environment..."
  rm -rf .venv
fi

# Create venv if python executable doesn't exist
if [ ! -f "$VENV_PYTHON" ]; then
  echo "[1/3] Creating virtual environment (.venv)..."
  python3 -m venv .venv
else
  echo "[1/3] Virtual environment already exists."
fi

echo "[2/3] Installing Python dependencies..."
"$VENV_PYTHON" -m pip install --upgrade pip --quiet
"$VENV_PYTHON" -m pip install -r requirements.txt

if [ ! -f ".env" ]; then
  echo "[3/3] Creating .env from .env.example..."
  cp .env.example .env
else
  echo "[3/3] .env already exists (keeping your settings)."
fi

chmod +x start.sh install.sh 2>/dev/null || true
echo ""
echo "[OK] Installation complete!"
echo "     Run ./start.sh to launch NoneIT Agent."
