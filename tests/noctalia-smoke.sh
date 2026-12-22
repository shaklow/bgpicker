#!/usr/bin/env bash
# Called in the private HOME, D-Bus and headless Umbriel created by umbriel-smoke.sh.
set -euo pipefail
work=$1; root=$2; launcher=$3
test -d "$work/home"; test "$HOME" = "$work/home"; test -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY"
export XDG_CURRENT_DESKTOP=Umbriel XDG_SESSION_TYPE=wayland
# Only the isolated shell sees this config. Production never writes it.
mkdir -p "$XDG_CONFIG_HOME/noctalia" "$XDG_CONFIG_HOME/bgpicker" "$work/media" "$work/scenes/test"
probe="$work/material-primary.txt"
cat >"$XDG_CONFIG_HOME/noctalia/config.toml" <<TOML
[wallpaper]
enabled = false
[theme]
source = "wallpaper"
wallpaper_scheme = "m3-content"
[theme.templates.user.bgpicker_probe]
input_path = "$work/probe.input"
output_path = "$probe"
TOML
printf '{{ colors.primary.default.hex }}\n' >"$work/probe.input"
cat >"$XDG_CONFIG_HOME/bgpicker/config.toml" <<TOML
[paths]
wallpapers_dir = "$work/media"
videos_dir = "$work"
layered_dir = "$work/scenes"
TOML
blue="$work/blue with spaces.png"; red="$work/media/red.png"; scene="$work/scenes/test"
magick -size 64x64 xc:blue "$blue"; magick -size 64x64 xc:red "$red"
magick -size 64x64 xc:blue "$scene/01-base.png"; magick -size 64x64 xc:yellow "$scene/02-top.png"
noctalia >"$work/noctalia.log" 2>&1 & shellpid=$!
finish(){ rc=$?; set +e
  if ((rc)); then
    printf 'current=%s; scheme=%s; wallpaper.enabled=%s; material=%s\n' \
      "$(noctalia msg wallpaper-get)" "$(noctalia msg color-scheme-get)" \
      "$(noctalia msg config-get wallpaper.enabled)" "$(cat "$probe" 2>/dev/null)" >&2
    ls -lR "$XDG_RUNTIME_DIR"/bgpicker-noctalia-* "$XDG_STATE_HOME/bgpicker/noctalia-palettes" >&2
    cat "$XDG_RUNTIME_DIR"/bgpicker-noctalia-*/request.json >&2 || :
    "$launcher" status --no-start --json >&2 || :
    umbriel layers --json >&2 || :
    tail -n 50 -- "$work/noctalia.log" "$XDG_CACHE_HOME/noctalia/noctalia.log" >&2
  fi
  "$launcher" stop >/dev/null 2>&1 || :
  kill "$shellpid" 2>/dev/null || :; wait "$shellpid" 2>/dev/null || :
  exit "$rc"
}
trap finish EXIT
cli(){ "$launcher" "$@"; }
retry(){ for _ in {1..160}; do if "$@"; then return 0; fi; sleep .1; done; echo "timeout: $*" >&2; return 1; }
current(){ noctalia msg wallpaper-get 2>/dev/null; }
is_current(){ [[ "$(current)" == "$1" ]]; }
ready(){ kill -0 "$shellpid" && [[ "$(noctalia msg config-get wallpaper.enabled 2>/dev/null)" == false ]]; }
colored(){ [[ -s "$probe" ]] && grep -Eq '^#[[:xdigit:]]{6,8}$' "$probe"; }
hue(){
  colored || return 1
  local value r g b
  value=$(cat "$probe"); value=${value#\#}
  r=$((16#${value:0:2})); g=$((16#${value:2:2})); b=$((16#${value:4:2}))
  if [[ $1 == red ]]; then ((r > b+15 && r > g+15)); else ((b > r+15 && b > g+15)); fi
}
same_material(){ colored && [[ "$(cat "$probe")" == "$1" ]]; }
poster(){ local path; path="$(current)"; [[ "$path" == "$XDG_STATE_HOME/bgpicker/noctalia-palettes/"*/"$1"-*.png && -s "$path" ]]; }
retry ready
[[ "$(noctalia msg color-scheme-get)" == "wallpaper "* ]]
# Generation is async even after wallpaper-get switches; verify the actual hue,
# then round-trip the red palette instead of accepting a stale/default color.
cli apply-static "$red" --mode parallax
retry is_current "$red"; retry hue red; redcolor=$(cat "$probe")
cli apply-static "$blue"; retry is_current "$blue"; retry hue blue; bluecolor=$(cat "$probe")
cli apply-static "$red"; retry is_current "$red"; retry same_material "$redcolor"
printf 'Real Noctalia primary color blue=%s red=%s\n' "$bluecolor" "$redcolor"
# On restart no interactive apply is necessary. Simulate a shell with a stale wallpaper entry.
cli stop; noctalia msg wallpaper-set "$blue"; retry is_current "$blue"
cli startup; retry is_current "$red"
cli video normal "$work/demo.mp4"; retry poster video
video_poster=$(current); stamp=$(stat -c %Y "$video_poster")
cli video normal "$work/demo.mp4"; retry is_current "$video_poster"; test "$stamp" = "$(stat -c %Y "$video_poster")"
cli engine layered "$scene"; retry poster layered
# The yellow foreground actually contributes to the rendered representative image.
[[ "$(magick "$(current)" -depth 8 -format '%[pixel:p{0,0}]' info:)" == *'255,255,0'* || "$(magick "$(current)" -depth 8 -format '%[hex:p{0,0}]' info:)" == FFFF00* ]]
cli apply-static "$blue"; retry is_current "$blue"
# Red is the only catalog item; the current blue wallpaper is outside the catalog.
cli open
retry bash -c 'umbriel layers --json | jq -e "any(.[]; .namespace==\"bgpicker:overlay\" and .mapped)" >/dev/null'
# A headless seat starts without a physical keyboard. Keep the virtual keyboard
# connected across keymap/focus dispatch before sending Return, not just one
# immediate press as the virtual seat is first advertised.
sleep .8
for attempt in 1 2 3; do
  wtype -s 450 -k Home -s 250 -k Return -s 300
  for _ in {1..30}; do if is_current "$red"; then break 2; fi; sleep .1; done
done
retry is_current "$red"
echo 'PASS: selected the red image using the real picker keyboard UI.'
cli close
# Standalone swaybg does not run the native daemon; it must publish on its own.
noctalia msg wallpaper-set "$blue"; retry is_current "$blue"
cli engine simple; retry is_current "$red"
cli apply-static "$blue"; retry is_current "$blue"
# The IPC text protocol normally folds double spaces. Its alias must still open
# the exact original photo (not a distinct file with a single space).
unusual="$work/two  spaces.png"; cp -- "$red" "$unusual"
cli apply-static "$unusual"
alias_points_to(){ local path; path=$(current); [[ -L "$path" && "$path" -ef "$unusual" ]]; }
retry alias_points_to
cli apply-static "$blue"; retry is_current "$blue"
# A per-output override from a previous wallpaper tool wins over the default.
output=$(umbriel outputs --json | jq -er 'map(select(.enabled)) | first.name')
noctalia msg wallpaper-set "$output" "$red"
is_current "$blue"; test "$(noctalia msg wallpaper-get "$output")" = "$red"
cli apply-static "$blue"
monitor_blue(){ [[ "$(noctalia msg wallpaper-get "$output")" == "$blue" ]]; }
retry monitor_blue
# A real fixed preset must stay fixed even when the media changes.
noctalia msg color-scheme-set builtin Noctalia
[[ "$(noctalia msg color-scheme-get)" == "builtin Noctalia" ]]
cli apply-static "$red"; sleep 1
is_current "$blue"
[[ "$(noctalia msg config-get wallpaper.enabled)" == false ]]
backgrounds(){ umbriel layers --json | jq -e --argjson n "$1" '[.[]|select(.mapped and (.namespace=="bgpicker:wallpaper" or .namespace=="noctalia-wallpaper" or .namespace=="swaybg"))]|length==$n' >/dev/null; }
retry backgrounds 1
cli stop; retry backgrounds 0
echo 'PASS: real Noctalia Material color changed, startup recovered, stable video/layered posters, fixed palette preserved; only BgPicker renders its wallpaper.'
