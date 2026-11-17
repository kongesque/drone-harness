#!/bin/zsh
# Fly the real RoboMaster TT. Join the drone's Wi-Fi (RMTT-xxxxxx) first.
set -eu
exec "${0:A:h}/start-sim.command" --drone "$@"
