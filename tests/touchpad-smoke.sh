#!/usr/bin/env bash
# Only invoked inside umbriel-smoke.sh's newly created disposable HOME/compositor.
set -euo pipefail
work=$1; root=$2; launcher=$3
[[ "$HOME" == "$work/home" && "$XDG_RUNTIME_DIR" == "$work/run" && "$XDG_STATE_HOME" == "$work/state" ]]
[[ ${WLR_BACKENDS:-} == headless && -z ${DISPLAY:-} && "$WAYLAND_DISPLAY" != */* ]]
[[ "$UMBRIEL_SOCKET" == "$XDG_RUNTIME_DIR/umbriel-$WAYLAND_DISPLAY.sock" && -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]]
export BGPICKER_TEST_PRIVATE_DISPLAY="$WAYLAND_DISPLAY"
source_dir="$root/tests/fixtures"
probe_dir="$work/touchpad-test"; mkdir -p "$probe_dir"/{images,videos,layered} "$XDG_CONFIG_HOME/bgpicker"
xml="$source_dir/wlr-virtual-pointer-unstable-v1.xml"
wayland-scanner client-header "$xml" "$probe_dir/vptr.h"
wayland-scanner private-code "$xml" "$probe_dir/vptr-protocol.c"
cc -std=c11 -Wall -Wextra -Werror -I"$probe_dir" "$source_dir/touchpad-pointer.c" "$probe_dir/vptr-protocol.c" \
   $(pkg-config --cflags --libs wayland-client) -o "$probe_dir/probe"
cp -- "$root/tests/fixtures/blue.png" "$probe_dir/images/01.png"
cp -- "$root/tests/fixtures/red-green.png" "$probe_dir/images/02.png"
for f in 03 04 05; do cp -- "$root/tests/fixtures/blue.png" "$probe_dir/images/$f.png"; done
cp -- "$work/demo.mp4" "$probe_dir/videos/01.mp4"
cat > "$XDG_CONFIG_HOME/bgpicker/config.toml" <<TOML
[paths]
wallpapers_dir = "$probe_dir/images"
videos_dir = "$probe_dir/videos"
layered_dir = "$probe_dir/layered"
TOML
cli(){ "$launcher" "$@"; }
retry(){ for _ in {1..120}; do if "$@"; then return 0; fi; sleep .1; done; echo "timeout: $*" >&2; return 1; }
state(){ cli status --no-start --json 2>/dev/null | jq -e "$1" >/dev/null; }
overlay(){ umbriel layers --json | jq -e --argjson n "$1" '[.[] | select(.namespace == "bgpicker:overlay" and .mapped)] | length == $n' >/dev/null; }
# With no physical device the compositor initially advertises no pointer capability.
# Have the fixed-gesture probe create its device before launching each real picker.
gesture(){
    local d ready go pid mark
    d=$(mktemp -d "$probe_dir/input.XXXXXX"); ready="$d/ready"; go="$d/go"
    local log="$XDG_CACHE_HOME/bgpicker/picker.log"
    mark=0; [[ ! -f "$log" ]] || mark=$(wc -l <"$log")
    "$probe_dir/probe" "$1" "$ready" "$go" & pid=$!
    retry test -f "$ready"
    WAYLAND_DEBUG=client "$launcher" open
    retry overlay 1
    # Observe the actual new picker pointer focus before delivering anything, not a sleep.
    retry awk -v n="$mark" 'NR>n && /wl_pointer[@#][0-9]+\.enter\(/ {focus=1}
        NR>n && /wl_pointer[@#][0-9]+\.leave\(/ {focus=0} END{exit !focus}' "$log"
    if [[ -n ${2:-} ]]; then
        local cfg="$XDG_CONFIG_HOME/bgpicker/config.toml"
        { sed '/^\[picker\]/,$d' "$cfg"; printf '\n[picker]\ncircular_layout = %s\n' "$2"; } > "$cfg.next"
        mv -- "$cfg.next" "$cfg"
        retry awk -v n="$mark" -v s="Updated picker layout: mode=Wrap circular_layout=$2" 'NR>n && index($0,s){hit=1} END{exit !hit}' "$log"
        cli config dump --json | jq -e --argjson on "$2" '.picker.circular_layout == $on' >/dev/null
    fi
    sleep .4
    : > "$go"
    wait "$pid"
    retry awk -v n="$mark" 'NR>n && /wl_pointer[@#][0-9]+\.axis\(/ {seen=1} END{exit !seen}' "$log"
    if [[ $1 == finger-* ]]; then
        retry awk -v n="$mark" 'NR>n && /wl_pointer[@#][0-9]+\.axis_stop\(/ {seen=1} END{exit !seen}' "$log"
    fi
    echo "PASS: private overlay actually received the $1 axis frames"
}
diagnose(){
    local rc=$?
    if ((rc)); then
        echo "Private picker pointer trace:" >&2
        grep -E 'wl_(seat|pointer)[@#].*(capabilities|get_pointer|enter|leave|axis|frame)' "$XDG_CACHE_HOME/bgpicker/picker.log" |
            tail -100 >&2 || :
    fi
}
trap diagnose EXIT
confirm(){ wtype -s 150 -k Return; retry overlay 0; }
cli apply-static "$probe_dir/images/01.png" --mode parallax
retry state '.engine != "video" and (.currentWallpaper | endswith("/images/01.png"))'
cli catalog | jq -e '([.images[].fileName]==["01.png","02.png","03.png","04.png","05.png"]) and ([.videos[].fileName]==["01.mp4"])' >/dev/null
gesture finger-right
sleep .35; state '.engine != "video" and (.currentWallpaper | endswith("/images/01.png"))'
confirm
retry state '.engine != "video" and (.currentWallpaper | endswith("/images/04.png"))'
gesture finger-down
sleep .6; state '.engine != "video" and (.currentWallpaper | endswith("/images/04.png"))'
confirm; retry state '.engine == "video" and (.currentVideo | endswith("/videos/01.mp4"))'
gesture wheel-up
sleep .6; state '.engine == "video"'
confirm; retry state '.engine != "video" and (.currentWallpaper | endswith("/images/04.png"))'
# Start at 04 both times. Same continuous 3.9 -> -1.3 finger displacement:
# ring crosses 05/01 -> 02; straight layout reaches 05, reverses -> 04.
gesture finger-right true
state '.currentWallpaper | endswith("/images/04.png")'
confirm; retry state '.currentWallpaper | endswith("/images/02.png")'
cli apply-static "$probe_dir/images/04.png" --mode parallax
retry state '.currentWallpaper | endswith("/images/04.png")'
gesture finger-right false
state '.currentWallpaper | endswith("/images/04.png")'
confirm; retry state '.currentWallpaper | endswith("/images/04.png")'
echo 'PASS: live circular_layout on/off switches the real picker, preserves selection and never applies on lift.'
cli stop
echo 'PASS: real headless Wayland FINGER multi-card continuous horizontal with mid-gesture reversal, vertical, axis_stop and mouse wheel browse; only Enter changes applied wallpaper.'
