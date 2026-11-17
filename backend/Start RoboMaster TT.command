#!/bin/zsh
# Fly the real RoboMaster TT. Join the drone's Wi-Fi (RMTT-xxxxxx) first.
set -eu
cd -- "${0:A:h}"
exec ./"Start Simulator.command" --drone "$@"
