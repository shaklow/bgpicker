#!/usr/bin/env bash
# Friendly aliases; bgpickerctl is the only picker/daemon controller on Umbriel.
set -euo pipefail
dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
bin() {
    local name="$1" override="$2"
    if [[ -n "$override" ]]; then printf '%s\n' "$override"; return; fi
    if [[ "$dir" == /usr/bin && -x "$dir/$name" ]]; then printf '%s\n' "$dir/$name"; return; fi
    for p in "$dir/target/release/$name" "$dir/target/debug/$name"; do
        if [[ -x "$p" ]]; then printf '%s\n' "$p"; return; fi
    done
    command -v "$name" && return
    echo "BgPicker: $name not found; run ./deploy.sh in this checkout first." >&2
    return 1
}
case "${1:-toggle}" in
  lockscreen-path)
    [[ $# == 1 ]] || { echo "Usage: bgpicker lockscreen-path" >&2; exit 2; }
    real_dir="$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")"
    if [[ -x "$real_dir/noctalia_palette.py" ]]; then helper="$real_dir/noctalia_palette.py"
    else helper="$real_dir/../share/bgpicker/noctalia_palette.py"; fi
    exec "$helper" lockscreen-path ;;
  layered) shift; exec "$(bin bgpicker-layered "${BGPICKER_LAYERED:-}")" "$@" ;;
esac
ctl="$(bin bgpickerctl "${BGPICKERCTL:-}")"
case "${1:-toggle}" in
  toggle|open|close|next|prev) exec "$ctl" picker "${1:-toggle}" ;;
  engine)
    shift
    case "${1:-status}" in
      status) if [[ "$(cat "${XDG_STATE_HOME:-$HOME/.local/state}/bgpicker/engine" 2>/dev/null || :)" == simple ]]; then echo simple; else exec "$ctl" engine status; fi ;;
      startup) exec "$ctl" startup ;;
      layered) if [[ $# == 2 ]]; then exec "$ctl" apply-layered "$2"; fi; exec "$ctl" engine "$@" ;;
      full) case $# in 2) exec "$ctl" apply-static "$2";; 3) exec "$ctl" apply-static "$2" --mode "$3";; *) exec "$ctl" engine "$@";; esac ;;
      video) shift; if [[ $# -gt 0 ]]; then exec "$ctl" apply-video "$@"; fi; exec "$ctl" engine video ;;
      *) exec "$ctl" engine "$@" ;;
    esac ;;
  video) shift; case "${1:-status}" in normal|parallax) exec "$ctl" apply-video "$@";; *) exec "$ctl" video "${@:-status}";; esac ;;
  placeholder) shift; exec "$ctl" startup-placeholder "$@" ;;
  trim) shift; exec "$ctl" clear-cache "$@" ;;
  *) exec "$ctl" "$@" ;;
esac
