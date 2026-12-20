#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"
export PYTHONPATH="$REPO_ROOT"
PORT="${1:-8765}"

PY_EXE="$REPO_ROOT/.venv/bin/python"
if [ ! -f "$PY_EXE" ]; then
  echo "[1/2] Creating virtual environment .venv..."
  python3 -m venv "$REPO_ROOT/.venv"
  echo "[2/2] Installing dependencies..."
  "$PY_EXE" -m pip install -r "$REPO_ROOT/requirements.txt"
fi

echo "Starting Reducer Course-Design Workbench v1.1 at http://127.0.0.1:$PORT"
exec "$PY_EXE" -m uvicorn apps.course_design_workbench.server:app --host 127.0.0.1 --port "$PORT"
