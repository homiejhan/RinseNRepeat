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

# Setup creates .venv/setup-complete once everything is installed. Without it,
# setup was cut short (say, the window was closed) and starts over from scratch.
if [ ! -f .venv/setup-complete ]; then
  echo "Setting up RinseNRepeat (first run only)..."
  command -v python3 >/dev/null 2>&1 ||
    fail "Python 3 isn't installed. Get it from https://www.python.org/downloads/ and run this again."
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
    fail "RinseNRepeat needs Python 3.9 or newer. Get it from https://www.python.org/downloads/"
  python3 -c 'import tkinter' 2>/dev/null ||
    fail "This Python has no Tkinter. Install Python from https://www.python.org/downloads/ (macOS),
or your system's python3-tk package (Linux), then run this again."
  rm -rf .venv
  if ! python3 -m venv .venv || ! .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt; then
    rm -rf .venv
    fail "Couldn't install what RinseNRepeat needs. Check your internet connection and try again."
  fi
  touch .venv/setup-complete
fi

exec .venv/bin/python run.py
