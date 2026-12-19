#!/usr/bin/env bash
# Windowed smoke test for local Wallpaper Engine scenes. No desktop changes.
set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
work="$root/_build/we06"
library="${WE_LIBRARY:-$root/Wallpaper Engine}"
assets="${WE_ASSETS:-$library/assets}"
scene="${1:-$library/1162017789}"
player="$work/build/output/linux-wallpaperengine"

if [[ ! -x "$player" ]]; then
    echo "Build linux-wallpaperengine first (see docs/dev.md)." >&2
    exit 1
fi
if [[ ! -d "$assets/shaders" || ! -d "$assets/materials" ]]; then
    echo "Missing Wallpaper Engine resources in $assets" >&2
    exit 1
fi
if [[ ! -f "$scene/project.json" || ! -f "$scene/scene.pkg" ]]; then
    echo "Expected project.json and scene.pkg in $scene" >&2
    exit 1
fi

scene=$(realpath -- "$scene")
assets=$(realpath -- "$assets")
local_lib="$work/deps/usr/lib/$(uname -m)-linux-gnu"
if [[ -d "$local_lib" ]]; then
    export LD_LIBRARY_PATH="$local_lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
cd "$work/build/output"
exec "$player" --assets-dir "$assets" --scaling fill --fps 30 --silent \
    --no-audio-processing --noautomute "$scene"
