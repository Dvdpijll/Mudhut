#!/bin/sh
# Run a verified local release bundle; no remote scripts or automatic Docker installation.
set -eu
command -v python3 >/dev/null 2>&1 || { printf '%s\n' 'Python 3 is required.' >&2; exit 1; }
INSTALL_SOURCE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$INSTALL_SOURCE/scripts/install.py" "$@"
