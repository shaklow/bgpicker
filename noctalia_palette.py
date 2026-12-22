#!/usr/bin/env python3
"""Offer the current media to Noctalia v5's *external wallpaper* palette mode.

No shell, config edits or screenshot polling. Actual drawing is BgPicker's job.
One detached worker per Wayland display; requests are coalesced even across the
native daemon and the standalone swaybg path. Does not require a running daemon.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


def session():
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    display = os.environ.get("WAYLAND_DISPLAY")
    if not runtime or not Path(runtime).is_absolute() or not display:
        raise ValueError("not a Wayland session")
    base = Path(runtime)
    if base.stat().st_uid != os.getuid():
        raise ValueError("invalid runtime owner")
    tag = hashlib.sha256(os.fsencode(display)).hexdigest()[:20]
    work = base / ("bgpicker-noctalia-" + tag)
    work.mkdir(mode=0o700, exist_ok=True)
    if work.is_symlink() or work.stat().st_uid != os.getuid() or work.stat().st_mode & 0o077:
        raise ValueError("unsafe runtime directory")
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    if not state.is_absolute():
        state = Path.home() / ".local/state"
    return work, state / "bgpicker/noctalia-palettes" / tag


@contextlib.contextmanager
def gate(work):
    with (work / "gate").open("a+b") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def read(work):
    try:
        return json.loads((work / "request.json").read_bytes())
    except (OSError, ValueError):
        return {}


def submit(kind, media, seq):
    if kind not in ("static", "video", "layered"):
        return
    if os.environ.get("BGPICKER_NOCTALIA_SYNC", "1") == "0" or not shutil.which("noctalia"):
        return
    work, _ = session()
    media = Path(media).resolve(strict=True)
    if (not media.is_dir() if kind == "layered" else not media.is_file()):
        return
    with gate(work):
        if seq < read(work).get("seq", 0):  # A slower-starting older submitter.
            return
        tmp = work / "request.tmp"
        tmp.write_text(json.dumps({"seq": seq, "kind": kind, "media": str(media)}))
        tmp.replace(work / "request.json")
        with (work / "worker").open("a+b") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_worker", str(lock.fileno())],
                             pass_fds=(lock.fileno(),), cwd="/", start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # Child inherits the locked open-file description. Do not LOCK_UN here.


def msg(*args):
    try:
        r = subprocess.run(["noctalia", "msg", *args], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2.5, check=False)
        if r.returncode == 0:
            value = os.fsdecode(r.stdout).rstrip("\r\n")
            return None if value.startswith("error: ") else value
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def policy():
    enabled = msg("config-get", "wallpaper.enabled")
    if enabled is None:
        return None  # Shell can start after BgPicker at login.
    if enabled.strip() != "false":
        return False  # Never ask a second renderer to draw over BgPicker.
    source = msg("config-get", "theme.source")
    if source is None:
        return None
    if source.strip().strip("\"'") != "wallpaper":
        return False
    active = msg("color-scheme-get")
    return None if active is None else active.split()[:1] == ["wallpaper"]


def different_output(image):
    # A former per-monitor provider can leave an override even when the default
    # is already correct. A global wallpaper-set updates all connected monitors.
    # Ask only on the dedupe path; ordinary switches need no output enumeration.
    try:
        result = subprocess.run(["umbriel", "outputs", "--json"], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                timeout=2, check=True)
        outputs = json.loads(result.stdout)
        for item in outputs if isinstance(outputs, list) else []:
            if not isinstance(item, dict) or not item.get("enabled"):
                continue
            name = item.get("name")
            if isinstance(name, str) and name and not re.search(r"\s", name):
                old = msg("wallpaper-get", name)
                if old is not None and old != image:
                    return True
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return False


def digest(kind, paths):
    h = hashlib.sha256(("bgpicker-noctalia-poster-v1:" + kind).encode())
    for p in paths:
        s = p.stat()
        h.update(os.fsencode(p) + b"\0" + f"{s.st_size}:{s.st_mtime_ns}:{s.st_ctime_ns}:{s.st_ino}\0".encode())
    return h.hexdigest()


def picture(req, data):
    media, kind = Path(req["media"]), req["kind"]
    if kind == "static":
        return media if media.is_file() else None
    layers = []
    if kind == "layered":
        for n in ("preview-composite.jpg", "preview-composite.png", "00-original.jpg", "00-original.png"):
            p = media / n
            if p.is_file() and p.stat().st_size:
                return p
        layers = sorted(p for p in media.iterdir() if p.is_file()
                        and re.match(r"^0[1-8]-", p.name) and p.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg", ".bmp", ".gif"))
        if not 2 <= len(layers) <= 8:
            return None
    key = digest(kind, layers or [media])
    data.mkdir(parents=True, exist_ok=True)
    target = data / (kind + "-" + key + ".png")
    if target.is_file() and target.stat().st_size:
        return target
    tmp = data / ("." + key + "." + str(os.getpid()) + ".tmp.png")
    if kind == "video":
        # One representative frame from a small batch, downscaled before selection.
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
               "-threads", "1", "-i", str(media), "-map", "0:v:0", "-an", "-sn", "-dn",
               "-vf", "scale=384:384:force_original_aspect_ratio=decrease,thumbnail=12",
               "-frames:v", "1", "-threads", "1", str(tmp)]
    else:
        # Validated scenes have the same canvas; sample all layers in z-order.
        cmd = ["magick", "-limit", "thread", "1"]
        for layer in layers:
            cmd += ["(", str(layer) + "[0]", "-thumbnail", "384x384>", "+repage", ")"]
        cmd += ["-background", "none", "-layers", "flatten", "-strip", str(tmp)]
    try:
        r = subprocess.run(cmd, timeout=15, check=False, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size:
            os.replace(tmp, target)
            return target
        return None
    finally:
        tmp.unlink(missing_ok=True)


def ipc_picture(path, data, work):
    # v5 joins whitespace-separated IPC tokens with a single space. Ordinary
    # spaces survive, but doubled spaces/tabs/newlines could name another file.
    # A stable, private alias still points to the *original* full-resolution image.
    def safe(p):
        return not re.search(r"[\t\r\n\v\f]| {2,}| $", str(p))
    if safe(path):
        return path
    base = data if safe(data) else work
    if not safe(base):
        return None
    aliases = base / "aliases"
    aliases.mkdir(parents=True, exist_ok=True)
    ext = path.suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
        ext = ".image"
    link = aliases / (hashlib.sha256(os.fsencode(path)).hexdigest() + ext)
    if not link.is_symlink() or os.readlink(link) != str(path):
        tmp = aliases / ("." + str(os.getpid()) + ".link")
        tmp.unlink(missing_ok=True)
        tmp.symlink_to(path)
        os.replace(tmp, link)
    return link


def drain(fd):
    work, data = session()
    last_seq, deadline, delay = None, 0, 0.2
    while True:
        req = read(work)
        seq = req.get("seq")
        if seq is None:
            return
        if seq != last_seq:
            last_seq, deadline, delay = seq, time.monotonic() + 60, 0.2
        retry = False
        try:
            allow = policy()
            retry = allow is None
            if allow:
                image = picture(req, data)
                image = ipc_picture(image, data, work) if image else None
                if image:
                    current = msg("wallpaper-get")
                    if current is None:
                        retry = True
                    elif (current != str(image) or different_output(str(image))) and read(work).get("seq") == seq:
                        # Theme/renderer can change while FFmpeg prepares a poster.
                        allow = policy()
                        retry = allow is None or (allow and read(work).get("seq") == seq
                                                   and msg("wallpaper-set", str(image)) is None)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass  # Shell integration is optional; never break/apply a fallback wallpaper.
        if retry and time.monotonic() < deadline:
            until = min(deadline, time.monotonic() + delay)
            while time.monotonic() < until and read(work).get("seq") == seq:
                time.sleep(min(0.15, max(0, until - time.monotonic())))
            delay = min(8, delay * 2)
            continue
        # New submitters serialize with this final recheck/release: no lost wakeup.
        with gate(work):
            if read(work).get("seq") == seq:
                fcntl.flock(fd, fcntl.LOCK_UN)
                return


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["_worker"] and len(sys.argv) == 3:
            drain(int(sys.argv[2]))
        elif len(sys.argv) in (4, 5) and sys.argv[1] == "submit":
            submit(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) == 5 else time.monotonic_ns())
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
