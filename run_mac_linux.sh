#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"

if [ ! -d ".venv" ]; then
  "$PYTHON" -m venv .venv
fi

. .venv/bin/activate
python -m pip install --disable-pip-version-check -q -r requirements.txt

export KB_ADMIN_TOKEN="${KB_ADMIN_TOKEN:-kb-local-admin-change-me}"

echo "KB Search: http://127.0.0.1:8080"
echo "Crawler:   http://127.0.0.1:8080/admin"
echo "Local admin token: $KB_ADMIN_TOKEN"

python app.py
