#!/bin/bash
# Double-click to start RinseNRepeat on macOS (or run ./RinseNRepeat.command on Linux).
# The first run sets it up, which needs Python 3.9 or newer and an internet connection.
cd "$(dirname "$0")" || exit 1

fail() {
  echo
  echo "$1"
  read -r -p "Press Return to close this window. "
  exit 1
}

if [ ! -x .venv/bin/python ]; then
  echo "Setting up RinseNRepeat (first run only)..."
  command -v python3 >/dev/null 2>&1 ||
    fail "Python 3 isn't installed. Get it from https://www.python.org/downloads/ and run this again."
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
    fail "RinseNRepeat needs Python 3.9 or newer. Get it from https://www.python.org/downloads/"
  python3 -c 'import tkinter' 2>/dev/null ||
    fail "This Python has no Tkinter. Install Python from https://www.python.org/downloads/ (macOS),
or your system's python3-tk package (Linux), then run this again."
  if ! python3 -m venv .venv || ! .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt; then
    rm -rf .venv
    fail "Couldn't install what RinseNRepeat needs. Check your internet connection and try again."
  fi
fi

exec .venv/bin/python run.py
