#!/bin/zsh
set -eu
cd -- "${0:A:h}"
exec "$PWD/.venv/bin/python" "$PWD/scripts/baseline_service.py" "$@"
