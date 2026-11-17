#!/bin/zsh
# Start Drone Harness with the built-in RoboMaster TT simulator and open the flight console.
set -eu
cd -- "${0:A:h:h}"  # server/
if [[ ! -x .venv/bin/python ]]; then
    command -v uv >/dev/null || { print -u2 'Install uv first: https://docs.astral.sh/uv/'; exit 1; }
    uv venv -q --python 3.12 .venv
    uv pip install -q --python .venv/bin/python -e .
fi
exec .venv/bin/python -m drone_harness "$@"
