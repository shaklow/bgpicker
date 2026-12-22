#!/usr/bin/env bash
# Conservative uninstall: retain checkout, personal media and compositor/shell config.
set -euo pipefail
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"; preview=false; yes=false; purge=false
usage(){ echo 'Usage: ./uninstall.sh [--dry-run] [-y] [--purge-data] [--bin-dir DIR]'; }
while (($#)); do case "$1" in
  --dry-run) preview=true;; -y|--yes) yes=true;; --purge-data) purge=true;;
  --bin-dir) [[ $# -ge 2 ]] || { usage; exit 2; }; bin_dir="$2"; shift;;
  --bin-dir=*) bin_dir="${1#*=}";; -h|--help) usage; exit;; *) usage >&2; exit 2;;
esac; shift; done
if ! "$preview" && ! "$yes"; then read -r -p 'Remove this checkout’s BgPicker links (and selected data)? [y/N] ' reply; [[ "$reply" =~ ^[Yy]([Ee][Ss])?$ ]] || exit; fi
run(){ if "$preview"; then printf '[dry-run] '; printf '%q ' "$@"; printf '\n'; else "$@"; fi; }
if [[ -x "$repo/target/release/bgpickerctl" && -n "${WAYLAND_DISPLAY:-}" ]]; then run "$repo/target/release/bgpickerctl" --project-dir "$repo" stop || :; fi
for name in bgpickerctl bgpicker-daemon bgpicker-picker bgpicker-splash bgpicker-layered; do
  f="$bin_dir/$name"; [[ -L "$f" && "$(readlink -m -- "$f")" == "$repo/target/release/$name" ]] || continue
  run unlink "$f"
done
if "$purge"; then
  for parent in "${XDG_CONFIG_HOME:-$HOME/.config}" "${XDG_CACHE_HOME:-$HOME/.cache}" "${XDG_STATE_HOME:-$HOME/.local/state}"; do
    [[ "$parent" == /* && "$parent" != / ]] || { echo "Unsafe XDG directory: $parent" >&2; exit 1; }
    run rm -rf -- "$parent/bgpicker"
  done
fi
echo 'Kept repository, media and desktop configuration. Remove any manually added Umbriel bind/autostart entry.'
