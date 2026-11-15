#!/bin/zsh
set -eu
cd -- "${0:A:h}"
exec ./"Run Baseline.command" --mode full "$@"
