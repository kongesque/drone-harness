#!/bin/zsh
set -eu
cd -- "${0:A:h}"
export PYTHONPATH="$PWD/scripts/compat:$PWD/vendor/talk-to-fly/src"
exec "$PWD/.venv/bin/python" "$PWD/scripts/simulation.py" "$@"
