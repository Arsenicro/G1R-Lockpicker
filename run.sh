#!/usr/bin/env bash
# Starts G1R Lockpick Helper. The first start creates a private Python environment in .venv.
set -euo pipefail
cd "$(dirname "$0")"

if ! .venv/bin/python -c "import tkinter, pip" >/dev/null 2>&1; then
  if ! python3 -c "import sys, tkinter, venv, ensurepip; sys.exit(sys.version_info < (3, 10))" >/dev/null 2>&1; then
    echo "Python 3.10 or newer with tkinter and venv is required. Install it, then run this again:"
    echo "  Ubuntu/Debian: sudo apt install python3 python3-tk python3-venv"
    echo "  Fedora:        sudo dnf install python3 python3-tkinter"
    echo "  Arch:          sudo pacman -S python tk"
    exit 1
  fi
  echo "First start: setting up. This takes a few minutes and needs internet..."
  python3 -m venv --clear .venv
fi

.venv/bin/python -m pip install -q --disable-pip-version-check -r app/requirements.txt
exec .venv/bin/python app/main.py
