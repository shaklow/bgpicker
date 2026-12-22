#!/usr/bin/env bash
# Called in the private HOME, D-Bus and headless Umbriel created by umbriel-smoke.sh.
set -euo pipefail
work=$1; root=$2; launcher=$3
test -d "$work/home"; test "$HOME" = "$work/home"; test -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY"
export XDG_CURRENT_DESKTOP=Umbriel XDG_SESSION_TYPE=wayland
# Only the isolated shell sees this config. Production never writes it.
mkdir -p "$XDG_CONFIG_HOME/noctalia" "$XDG_CONFIG_HOME/bgpicker" "$work/media/相册 A/deep" "$work/media/scenes/分类/test/inside" "$work/videos/A" "$work/videos/B"
probe="$work/material-primary.txt"
managed=$("$launcher" lockscreen-path)
[[ "$managed" == "$work/state/bgpicker/lockscreen/current.png" ]]
cat >"$XDG_CONFIG_HOME/noctalia/config.toml" <<TOML
[wallpaper]
enabled = false
[lockscreen]
wallpaper = "$managed"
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
videos_dir = "$work/videos"
layered_dir = "$work/media/scenes"
TOML
blue="$work/blue with spaces.png"; red="$work/media/相册 A/deep/red.png"; scene="$work/media/scenes/分类/test"
magick -size 64x64 xc:blue "$blue"; magick -size 64x64 xc:red "$red"
magick -size 64x64 xc:blue "$scene/01-base.png"; magick -size 64x64 xc:yellow "$scene/02-top.png"
cp -- "$scene/01-base.png" "$scene/inside/01-a.png"
cp -- "$scene/02-top.png" "$scene/inside/02-b.png"
cp -- "$work/demo.mp4" "$work/videos/A/clip.mp4"; cp -- "$work/demo.mp4" "$work/videos/B/clip.mp4"
ln -s "$work/media" "$work/media/相册 A/deep/loop"; ln -s "$blue" "$work/media/external.png"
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
# Existing and custom roots recurse; equal basenames stay independently selectable
# and cache to distinct paths. Layers remain one scene, never static wallpaper.
mkdir -p "$work/media/tmp/child"
cp -- "$blue" "$work/media/tmp/child/red.png"
cli catalog | jq -e '([.images[].fileName]==["tmp/child/red.png","相册 A/deep/red.png"]) and
  ([.images[].thumbnailUrl]|unique|length==2) and ([.videos[].fileName]==["A/clip.mp4","B/clip.mp4"])' >/dev/null
cli layered-catalog | jq -e '[.images[].fileName]==["分类/test"]' >/dev/null
rm -- "$work/media/tmp/child/red.png"
cli catalog | jq -e '[.images[].fileName]==["相册 A/deep/red.png"]' >/dev/null
echo 'PASS: recursive custom static/video and scene catalogs, noncolliding thumbnails, removed media rescanned.'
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
cli video normal "$work/videos/A/clip.mp4"
cli video next
clip_selected(){ cli status --no-start --json | jq -e --arg p "$work/videos/B/clip.mp4" '.currentVideo==$p' >/dev/null; }
retry clip_selected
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
echo 'PASS: selected the deeply nested red image from a custom folder using the real picker keyboard UI.'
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
bash "$root/tests/lockscreen-smoke.sh" "$work" "$launcher"
echo 'PASS: real Noctalia Material color changed, startup recovered, stable video/layered posters, fixed palette preserved; only BgPicker renders its wallpaper.'
