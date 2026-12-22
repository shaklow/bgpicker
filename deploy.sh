#!/usr/bin/env bash
# Install only BgPicker files. Umbriel and Noctalia settings belong to the user.
set -euo pipefail
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"; cfg="${XDG_CONFIG_HOME:-$HOME/.config}/bgpicker"
build=true; links=true; start=false; preview=false; check=false
bins=(bgpickerctl bgpicker-daemon bgpicker-picker bgpicker-splash bgpicker-layered)
usage(){ echo 'Usage: ./deploy.sh [--check-only] [--dry-run] [--skip-build] [--no-bin-link] [--bin-dir DIR] [--start|--no-start]'; }
while (($#)); do case "$1" in
  --check-only) check=true;; --dry-run) preview=true;; --skip-build) build=false;; --no-bin-link) links=false;;
  --bin-dir) [[ $# -ge 2 && -n "$2" ]] || { usage; exit 2; }; bin_dir="$2"; shift;;
  --bin-dir=*) bin_dir="${1#*=}";; --start) start=true;; --no-start) start=false;;
  -h|--help) usage; exit;; *) usage >&2; exit 2;;
esac; shift; done
run(){ if "$preview"; then printf '[dry-run] '; printf '%q ' "$@"; printf '\n'; else "$@"; fi; }
if "$build"; then
  for cmd in cargo rustc cc pkg-config; do command -v "$cmd" >/dev/null || { echo "Missing build tool: $cmd" >&2; exit 1; }; done
  pkg-config --print-errors --exists libavformat libavcodec libavutil libswscale libdrm wayland-client wayland-egl egl xkbcommon
fi
for cmd in umbriel magick ffmpeg swaybg; do
  command -v "$cmd" >/dev/null || echo "Not found: $cmd (session, thumbnails/video posters, or optional simple mode)" >&2
done
if "$check"; then echo "Build prerequisites checked; no files changed."; exit; fi
if "$build"; then run cargo build --release --locked --workspace --manifest-path "$repo/Cargo.toml" --target-dir "$repo/target"; fi
if ! "$preview"; then
  for name in "${bins[@]}"; do [[ -x "$repo/target/release/$name" ]] || { echo "Missing release binary: $name" >&2; exit 1; }; done
fi
run mkdir -p "$cfg" "$repo/wallpapers" "$repo/dynamic" "$repo/layered"
if [[ ! -e "$cfg/config.toml" && ! -e "$cfg/settings.json" ]]; then run cp -n "$repo/config.example.toml" "$cfg/config.toml"; fi
if "$links"; then
  run mkdir -p "$bin_dir"
  for name in "${bins[@]}"; do
    dst="$bin_dir/$name"; src="$repo/target/release/$name"
    if [[ -e "$dst" || -L "$dst" ]]; then
      [[ -L "$dst" && "$(readlink -f -- "$dst" || :)" == "$src" ]] || echo "Keeping existing $dst (use the checkout binary or choose --bin-dir)." >&2
    else run ln -s "$src" "$dst"; fi
  done
fi
echo "No compositor or shell settings were changed. See examples/umbriel.toml for optional setup."
if "$start"; then
  if ! "$preview"; then
    [[ -n "${WAYLAND_DISPLAY:-}" ]] && command -v umbriel >/dev/null && umbriel outputs --json >/dev/null ||
      { echo 'Run --start inside your Umbriel session, after disabling the other wallpaper provider.' >&2; exit 1; }
  fi
  run "$repo/target/release/bgpickerctl" --project-dir "$repo" startup
fi
