#!/usr/bin/env bash
# Run ONLY an isolated headless Umbriel, never the caller's active desktop.
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
launcher="${BGPICKER_TEST_LAUNCHER:-$root/bgpicker.sh}"
bin="${BGPICKER_TEST_BINDIR:-$root/target/debug}"; ctl="$bin/bgpickerctl"; test -x "$ctl"
command -v umbriel >/dev/null; command -v jq >/dev/null; command -v ffmpeg >/dev/null
work="$(mktemp -d)"; server=""
unset WAYLAND_DISPLAY DISPLAY UMBRIEL_SOCKET DBUS_SESSION_BUS_ADDRESS BGPICKER_USE_QS BGPICKER_SOCKET BGPICKER_PICKER_SOCKET
export HOME="$work/home" XDG_RUNTIME_DIR="$work/run" XDG_CONFIG_HOME="$work/config" XDG_STATE_HOME="$work/state" XDG_CACHE_HOME="$work/cache"
export BGPICKERCTL="$ctl" BGPICKER_DAEMON="$bin/bgpicker-daemon" BGPICKER_PICKER="$bin/bgpicker-picker"
export WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1 WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER_FORCE_SOFTWARE=1 WLR_RENDERER_ALLOW_SOFTWARE=1 LIBGL_ALWAYS_SOFTWARE=1 BGPICKER_VIDEO_HW=software
mkdir -p "$HOME" "$XDG_CONFIG_HOME/umbriel"; mkdir -m 700 "$XDG_RUNTIME_DIR"
finish(){ rc=$?; set +e
  if ((rc)) && [[ -S "${UMBRIEL_SOCKET:-}" ]]; then
    "$ctl" status --no-start --json >&2 || :
    umbriel layers --json >&2 || :
    umbriel outputs --json >&2 || :
  fi
  if [[ -n "${UMBRIEL_SOCKET:-}" ]]; then "$ctl" stop >/dev/null 2>&1; fi
  if [[ -n "$server" ]]; then kill "$server" 2>/dev/null; wait "$server" 2>/dev/null; fi
  if ((rc)); then for f in "$work"/umbriel.log "$XDG_CACHE_HOME"/bgpicker/{daemon,picker}.log; do [[ ! -f "$f" ]] || tail -80 "$f" >&2; done; fi
  rm -rf -- "$work"; exit "$rc"
}
trap finish EXIT
printf '[general]\nautostart = []\n[overview]\nbackground_blur = true\nworkspace_wallpaper = true\n' > "$XDG_CONFIG_HOME/umbriel/config.toml"
umbriel config validate
umbriel -c "$XDG_CONFIG_HOME/umbriel/config.toml" > "$work/umbriel.log" 2>&1 & server=$!
for _ in {1..150}; do
  kill -0 "$server" || exit 1
  for sock in "$XDG_RUNTIME_DIR"/umbriel-*.sock; do
    [[ -S "$sock" ]] || continue; export UMBRIEL_SOCKET="$sock"
    name="${sock##*/umbriel-}"; export WAYLAND_DISPLAY="${name%.sock}"; break 2
  done
  sleep .1
done
test -S "${UMBRIEL_SOCKET:?headless Umbriel socket missing}"
test -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY"
retry(){ local i; for i in {1..100}; do if "$@"; then return 0; fi; sleep .1; done; echo "timeout: $*" >&2; return 1; }
cli(){ "$launcher" "$@"; }
state(){ cli status --no-start --json 2>/dev/null | jq -e "$1" >/dev/null; }
layer(){ umbriel layers --json | jq -e --arg ns "$1" --argjson count "$2" '[.[] | select(.namespace == $ns and .mapped)] | length == $count' >/dev/null; }
export BGPICKER_NOCTALIA_SYNC=0 BGPICKER_LOCKSCREEN_SYNC=0
cli apply-static "$root/tests/fixtures/blue.png" --mode parallax
retry state '.umbrielConnected and (.outputs|length==1) and .mode=="parallax"'
retry layer bgpicker:wallpaper 1
retry layer bgpicker:backdrop 0
cli transition wave
cli apply-static "$root/tests/fixtures/red-green.png"
retry state '.currentWallpaper | endswith("red-green.png")'
ffmpeg -v error -f lavfi -i color=c=blue:s=96x64:r=12 -t 1 -c:v mpeg4 -y "$work/demo.mp4"
cli video normal "$work/demo.mp4"
retry state '.engine=="video" and (.currentVideo|endswith("demo.mp4"))'
cli open
retry layer bgpicker:overlay 1
cli close
retry layer bgpicker:overlay 0
umbriel msg overview-toggle
retry state '.overviewOpen'
umbriel msg overview-toggle
retry state '.overviewOpen | not'
cli stop
echo 'PASS: real Umbriel socket + Wayland surfaces, single wallpaper, static/video, picker, overview.'

if [[ ${BGPICKER_TEST_NOCTALIA:-0} == 1 ]]; then
  bash "$root/tests/touchpad-smoke.sh" "$work" "$root" "$launcher"
  unset BGPICKER_NOCTALIA_SYNC BGPICKER_LOCKSCREEN_SYNC BGPICKER_LOCKSCREEN_DIR
  dbus-run-session -- bash "$root/tests/noctalia-smoke.sh" "$work" "$root" "$launcher"
fi
