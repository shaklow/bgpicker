#!/usr/bin/env bash
# Called in *this script's own* disposable headless compositor, never in a live session.
# Prove actual Noctalia pixel loading by dimensions in its texture log, not by reading a config key.
set -euo pipefail
work=$1 launcher=$2
[[ "$HOME" == "$work/home" && "$XDG_RUNTIME_DIR" == "$work/run" && "$XDG_STATE_HOME" == "$work/state" ]]
[[ ${WLR_BACKENDS:-} == headless && -z ${DISPLAY:-} && "$WAYLAND_DISPLAY" != */* ]]
[[ "$UMBRIEL_SOCKET" == "$XDG_RUNTIME_DIR/umbriel-$WAYLAND_DISPLAY.sock" ]]
[[ -S "$UMBRIEL_SOCKET" && -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]]
managed=$("$launcher" lockscreen-path); [[ "$managed" == "$work/state/bgpicker/lockscreen/current.png" ]]
effective=$(noctalia msg config-get lockscreen.wallpaper)
[[ "$effective" == "$managed" || "$effective" == "\"$managed\"" || "$effective" == "'$managed'" ]]
[[ $(noctalia msg config-get wallpaper.enabled) == false ]]
[[ $(noctalia msg color-scheme-get) == 'builtin Noctalia' ]]
retry(){ for _ in {1..140}; do if "$@"; then return 0; fi; sleep .1; done; echo "timeout: $*" >&2; return 1; }
got_image(){ [[ -s "$managed" && $(magick identify -format %wx%h "$managed" 2>/dev/null) == "$1" ]]; }
uploaded(){
  local log; for log in "$work/noctalia.log" "$XDG_CACHE_HOME/noctalia/noctalia.log"; do
    [[ -r "$log" ]] || continue
    if grep -F "uploaded $managed (" "$log" | grep -F "from $1)" >/dev/null; then return 0; fi
  done; return 1
}
evicted(){
  local log; for log in "$work/noctalia.log" "$XDG_CACHE_HOME/noctalia/noctalia.log"; do
    [[ -r "$log" ]] && grep -Fq "evicted $managed" "$log" && return 0
  done; return 1
}
a="$work/private lock A.png"; b="$work/private lock B.png"
magick -size 91x63 xc:red "$a"; magick -size 107x73 xc:blue "$b"
"$launcher" apply-static "$a"; retry got_image 91x63
noctalia msg lockscreen-widgets-edit; retry uploaded 91x63
noctalia msg lockscreen-widgets-exit; retry evicted
"$launcher" apply-static "$b"; retry got_image 107x73
"$launcher" stop
# Last operation in this disposable test. No unlock attempt, test account, credential,
# capture or auth policy change: the parent destroys its private compositor after exit.
noctalia msg session lock; retry uploaded 107x73
echo 'PASS: real Noctalia released the preview texture; next private lock loaded new pixels at the same stable path with desktop rendering off and the fixed theme intact.'
