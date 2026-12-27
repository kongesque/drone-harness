#!/usr/bin/env bash
# Start Drone Harness: the flight server and its web page, together. Ctrl+C stops both.
#
#   ./start.sh                asks what you want
#   ./start.sh fly            the drone or the simulator: pick one on the page
#   ./start.sh practise       camera search in a simulated room, without a drone
#
# What follows goes to the server, for example: ./start.sh fly --speed 30
# start.local, if there is one, is read first, for example to put Node on the PATH. Git ignores it.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
[[ -f start.local ]] && . ./start.local

what=${1:-}
if [[ -z $what ]]; then
    echo "What do you want to do?"
    echo "  1  Fly: the drone or the simulator (you pick on the page)"
    echo "  2  Practise camera search, without the drone"
    read -rp "1 or 2: " what
else
    shift
fi

case $what in
    1|fly)
        extra=""
        api=8766 page=5173
        server=(-m drone_harness --port 8766) ;;
    2|practise|practice)
        extra="[vision]"
        api=8767 page=5174
        server=(-m drone_harness.realsim serve --scene find-blue-bottle --port 8767) ;;
    *) echo "Choose 1 (fly) or 2 (practise)." >&2; exit 2 ;;
esac

need() { command -v "$1" >/dev/null || { echo "Install $1 first: $2" >&2; exit 1; }; }
busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

if busy $api && busy $page; then
    echo "Already running: open http://127.0.0.1:$page"
    exit
fi
for port in $api $page; do
    if busy $port; then
        echo "Something already uses port $port, perhaps another Drone Harness. Stop it first." >&2
        exit 1
    fi
done
need node https://nodejs.org
need pnpm https://pnpm.io/installation

python=server/.venv/bin/python
if [[ ! -x $python ]]; then
    need uv https://docs.astral.sh/uv/
    uv venv -q --python 3.12 server/.venv
    uv pip install -q --python $python -e server
fi
if [[ -n $extra ]] && ! $python -c "import ultralytics" 2>/dev/null; then
    need uv https://docs.astral.sh/uv/
    echo "Installing the camera search (PyTorch, some gigabytes)…"
    uv pip install --python $python -e "server$extra"
fi
[[ -n $extra ]] && (cd server && .venv/bin/python -m drone_harness.vision)
[[ -d web/app/node_modules ]] || (cd web/app && pnpm install)

web=""
stop() { [[ -z $web ]] || kill "$web" 2>/dev/null || true; }
trap stop EXIT
(cd web/app && FLIGHT_SERVER_URL=http://127.0.0.1:$api exec node_modules/.bin/vite --host 127.0.0.1 --port $page --strictPort --logLevel warn) &
web=$!

echo
echo "Open http://127.0.0.1:$page   (Ctrl+C here stops everything)"
[[ $api == 8767 ]] && echo "The page says Drone, but this one is simulated. Try: Find my blue bottle."
echo
cd server
.venv/bin/python "${server[@]}" "$@"
