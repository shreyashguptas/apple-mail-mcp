#!/bin/bash
# Starts this fork's Apple Mail server from the code in this folder.
# It never downloads the server itself, only the libraries in requirements.lock,
# and only the exact files listed there. Arguments are ignored on purpose.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
lock="$here/requirements.lock"
venv="$here/venv"

say() { echo "[Apple Mail fork] $1" >&2; }

if ! cmp -s "$lock" "$venv/installed.lock"; then
    python=""
    for candidate in python3.13 python3.12 python3.14 python3.11 python3; do
        if command -v "$candidate" >/dev/null &&
            "$candidate" -c 'import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))'; then
            python="$candidate"
            break
        fi
    done
    [ -n "$python" ] || { say "Needs Python 3.11, 3.12, 3.13 or 3.14."; exit 1; }
    say "Setting up its libraries (first start, or the list changed)..."
    "$python" -m venv --clear "$venv" >&2
    "$venv/bin/python" -m pip install --quiet --disable-pip-version-check \
        --require-hashes --only-binary :all: -r "$lock" >&2
    cp "$lock" "$venv/installed.lock"
fi

exec "$venv/bin/python" "$here/../apple_mail_mcp.py"
