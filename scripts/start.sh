#!/usr/bin/env bash
# Starts the sample shop and the dashboard together for local use. Ctrl+C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env
PY="${PYTHON:-.venv/bin/python}"
[ -x "$PY" ] || command -v "$PY" >/dev/null || PY=python3

"$PY" -m verity_shop &
SHOP=$!
"$PY" -m verity &
DASH=$!
trap 'kill $SHOP $DASH 2>/dev/null' INT TERM EXIT
wait
