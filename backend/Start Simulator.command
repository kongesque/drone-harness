#!/bin/zsh
# Start Drone Harness with the built-in RoboMaster TT simulator and open the web UI.
set -eu
cd -- "${0:A:h}"
[[ -x .venv/bin/python ]] || { command -v uv >/dev/null || { print -u2 'Install uv first: https://docs.astral.sh/uv/'; exit 1; }; uv venv -q --python 3.12 .venv && uv pip install -q --python .venv/bin/python -e .; }
exec .venv/bin/python -m drone_harness "$@"
