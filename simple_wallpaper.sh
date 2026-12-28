#!/bin/bash
# One unmodified native swaybg on Umbriel; only retire instances launched by this checkout.
set -euo pipefail

DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/bgpicker"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/bgpicker"
mkdir -p "$CACHE" "$STATE" "$HOME/.cache"

atomic_write() {
    local target="$1" content="$2" tmp
    tmp="$(mktemp "${target}.tmp.XXXXXX")"
    printf '%s\n' "$content" > "$tmp"
    mv -f -- "$tmp" "$target"
}

stop_pid() {
    local file="$1" pid start actual exe swaybg_bin swaybg_real front_real cmdline arg
    [[ -f "$file" ]] || return 0
    read -r pid start < "$file" || { rm -f "$file"; return 0; }
    [[ "$pid" =~ ^[0-9]+$ && "${start:-}" =~ ^[0-9]+$ ]] || { rm -f "$file"; return 0; }
    actual="$(awk '{print $22}' "/proc/$pid/stat" 2>/dev/null || true)"
    [[ "$actual" == "$start" ]] || { rm -f "$file"; return 0; }
    exe="$(readlink -f "/proc/$pid/exe" 2>/dev/null || true)"
    swaybg_bin="$(command -v swaybg 2>/dev/null || true)"
    swaybg_real="$(readlink -f "$swaybg_bin" 2>/dev/null || true)"
    front_real="$(readlink -f "$CACHE/swaybg-front" 2>/dev/null || true)"
    if [[ "$exe" == "$CACHE/swaybg-front" || ( -n "$front_real" && "$exe" == "$front_real" ) || ( -n "$swaybg_bin" && "$exe" == "$swaybg_bin" ) || ( -n "$swaybg_real" && "$exe" == "$swaybg_real" ) ]]; then
        kill "$pid" 2>/dev/null || true
    else
        cmdline="$(tr '\0' '\n' < "/proc/$pid/cmdline" 2>/dev/null | head -n 4 || true)"
        while IFS= read -r arg; do
            [[ -n "$arg" ]] || continue
            if [[ "$arg" == "$CACHE/swaybg-front" || ( -n "$swaybg_bin" && "$arg" == "$swaybg_bin" ) ]]; then
                kill "$pid" 2>/dev/null || true
                break
            fi
        done <<< "$cmdline"
    fi
    rm -f "$file"
}

if [[ "${1:-}" == --stop ]]; then
    stop_pid "$STATE/simple-front.pid"
    stop_pid "$STATE/simple-back.pid"
    exit 0
fi

command -v umbriel >/dev/null && umbriel outputs --json >/dev/null || {
    echo "BgPicker: not connected to Umbriel; no wallpaper was changed." >&2; exit 1;
}

[[ $# -le 1 ]] || { echo "Usage: $0 [image_path | --stop]" >&2; exit 1; }

exec 9>"$CACHE/switch.lock"
flock 9

image="${1:-$(cat "$STATE/current_wallpaper" 2>/dev/null || true)}"
[[ -f "$image" ]] || { echo "BgPicker: no current wallpaper: $image" >&2; exit 1; }
image="$(realpath -e -- "$image")"
blur="$("$DIR/prepare_wallpaper.sh" "$image")"

# Umbriel mirrors the same background into overview; never patch swaybg or launch a blur layer.
setsid swaybg -i "$image" -m fill 9>&- </dev/null >>"$CACHE/simple-swaybg.log" 2>&1 & front=$!
sleep 0.3
front_start="$(awk '{print $22}' "/proc/$front/stat" 2>/dev/null || true)"
if [[ -z "$front_start" ]] || ! kill -0 "$front" 2>/dev/null; then
    echo "BgPicker: swaybg failed to start; see $CACHE/simple-swaybg.log" >&2
    exit 1
fi
stop_pid "$STATE/simple-front.pid"
stop_pid "$STATE/simple-back.pid" # retire an older managed pair if this checkout was upgraded
atomic_write "$STATE/simple-front.pid" "$front $front_start"
atomic_write "$STATE/current_wallpaper" "$image"
atomic_write "$HOME/.cache/current_swaybg_img" "$blur"

# The helper only enqueues and exits. Rendering and Noctalia settings stay independent.
if [[ -x "$DIR/noctalia_palette.py" ]] && { command -v noctalia >/dev/null || [[ ${BGPICKER_LOCKSCREEN_SYNC:-} == 1 ]]; }; then
    BGPICKER_NOCTALIA_REQUIRE_DISABLED=1 "$DIR/noctalia_palette.py" submit static "$image" 9>&- >/dev/null 2>&1 || :
fi
