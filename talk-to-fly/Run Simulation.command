#!/bin/zsh
set -eu
cd -- "${0:A:h}"
export PYTHONPATH="$PWD/compat:$PWD/source/src"
exec "$PWD/.venv/bin/python" "$PWD/simulation.py" "$@"
