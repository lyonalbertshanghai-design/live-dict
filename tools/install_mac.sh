#!/bin/sh
# Install LiveDict on macOS:   sh tools/install_mac.sh
# Makes a private Python environment in .venv, builds the dictionary (one time, ~615 MB download), creates
# ~/Applications/LiveDict.app and opens it. Safe to run again: finished steps are skipped.
set -e
cd "$(dirname "$0")/.."

PY=""
for p in python3 python3.14 python3.13 python3.12 python3.11 python3.10 \
         /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    PY="$p"; break
  fi
done
if [ -z "$PY" ]; then
  echo "LiveDict needs Python 3.10 or newer (the one that comes with macOS is 3.9)."
  echo "Install it from https://www.python.org/downloads/ or with: brew install python"
  echo "Then run this script again."
  exit 1
fi
echo "Using $("$PY" --version) ($(command -v "$PY"))"

[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

if [ ! -f data/dict.db ]; then
  .venv/bin/python tools/download_data.py
  .venv/bin/python tools/build_dict.py
fi

APP="$HOME/Applications/LiveDict.app"
if [ -d "$APP/Contents/Resources/Scripts" ]; then
  echo "$APP already exists"        # making it again would reset its Accessibility permission
else
  .venv/bin/python tools/make_shortcuts.py
fi
[ -n "$LIVEDICT_NO_OPEN" ] || open "$APP"
echo
echo "Done. LiveDict is in the menu bar. If macOS asks, allow LiveDict in"
echo "System Settings > Privacy & Security > Accessibility; double-click lookup starts working right away."
