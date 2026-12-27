#!/usr/bin/env bash
# Starts Kearsage. On first run (or if the app folder moved) it sets up a private Python
# environment that can also see the system's GTK WebKit, which draws the native window.
set -e
cd "$(dirname "$(readlink -f "$0")")"
if ! .venv/bin/python -c "import webview, anthropic, fastapi, pypdf" 2>/dev/null; then
  echo "Setting up Kearsage (first run)…"
  rm -rf .venv
  if command -v uv >/dev/null; then
    uv venv -q --python /usr/bin/python3 --system-site-packages .venv
    uv pip install -q --python .venv/bin/python -r requirements.txt
  else
    /usr/bin/python3 -m venv --system-site-packages .venv
    .venv/bin/pip install -q -r requirements.txt
  fi
fi
exec .venv/bin/python main.py "$@"
