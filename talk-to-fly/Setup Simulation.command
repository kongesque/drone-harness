#!/bin/zsh
# Install the pinned upstream projects and build native macOS SITL.
set -eu
cd -- "${0:A:h}"

command -v uv >/dev/null || { print -u2 'Install uv first: https://docs.astral.sh/uv/getting-started/installation/'; exit 1; }
xcode-select -p >/dev/null || { print -u2 'Install Xcode Command Line Tools first: xcode-select --install'; exit 1; }

clone_pinned() {
    local url="$1" directory="$2" revision="$3"
    if [[ ! -d "$directory" ]]; then
        git clone "$url" "$directory"
        git -C "$directory" checkout "$revision"
    fi
    if [[ "$(git -C "$directory" rev-parse HEAD)" != "$revision" ]]; then
        print -u2 "Expected $directory at $revision. Move your existing checkout aside before setup."
        exit 1
    fi
}

apply_local_patch() {
    local directory="$1" patch_path="$2"
    if git -C "$directory" apply --reverse --check "$patch_path" 2>/dev/null; then
        print "Patch already applied: ${patch_path:t}"
    else
        git -C "$directory" apply --check "$patch_path"
        git -C "$directory" apply "$patch_path"
    fi
}

mkdir -p vendor
clone_pinned https://github.com/jackm-morgan/Talk-to-Fly.git vendor/talk-to-fly 302e72864f6037e89036f8551ba5049ed78d0118
clone_pinned https://github.com/ArduPilot/ardupilot.git vendor/ardupilot 92b0cd788ec29406f26c6f9c31d5ceedbd1cc538
apply_local_patch vendor/talk-to-fly "$PWD/patches/talk-to-fly-deepseek.patch"
apply_local_patch vendor/talk-to-fly "$PWD/patches/talk-to-fly-reliability.patch"
apply_local_patch vendor/ardupilot "$PWD/patches/ardupilot-macos-linker.patch"
apply_local_patch vendor/ardupilot "$PWD/patches/ardupilot-macos-fp.patch"

if [[ ! -x .venv/bin/python ]]; then
    uv venv --python 3.11 .venv
fi
uv pip install --python .venv/bin/python -r requirements-simulation.lock
uv pip install --python .venv/bin/python --no-deps -e vendor/talk-to-fly
git -C vendor/ardupilot submodule update --init --depth 1 \
    modules/waf modules/mavlink modules/gtest \
    modules/DroneCAN/DSDL modules/DroneCAN/pydronecan \
    modules/DroneCAN/dronecan_dsdlc modules/DroneCAN/libcanard

cd vendor/ardupilot
../../.venv/bin/python waf configure --board sitl --no-submodule-update --disable-tests
../../.venv/bin/python waf copter -j 6
print 'Setup complete. Open Run Simulation.command to start the local simulator.'
