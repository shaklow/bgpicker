#!/usr/bin/env python3
"""Offer external palette media and an independent, persistent still for an opt-in lockscreen.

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
import subprocess
import sys
import time

sys.dont_write_bytecode = True  # do not write into a source checkout on a path query
import lockscreen_preview as managed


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
    palette, lock = managed.modes()
    try:
        preview = str(managed.preview_path()) if lock else None
    except ValueError:
        preview = None
    if not (palette or preview):
        return
    work, _ = session()
    media = Path(media).resolve(strict=True)
    if (not media.is_dir() if kind == "layered" else not media.is_file()):
        return
    require_disabled = os.environ.get("BGPICKER_NOCTALIA_REQUIRE_DISABLED") == "1"
    with gate(work):
        if seq < read(work).get("seq", 0):  # A slower-starting older submitter.
            return
        tmp = work / "request.tmp"
        tmp.write_text(json.dumps({"seq": seq, "kind": kind, "media": str(media),
                                   "palette": palette, "preview": preview,
                                   "require_disabled": require_disabled}))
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


def policy(require_disabled=False):
    enabled = msg("config-get", "wallpaper.enabled")
    if enabled is None:
        return None  # Shell can start after BgPicker at login.
    if require_disabled and enabled.strip() != "false":
        return False  # Background-layer fallback (swaybg) would be covered by Noctalia's still.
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


def media_inputs(req):
    """Return a directly usable still, or the actual sources of a generated poster."""
    media, kind = Path(req["media"]), req["kind"]
    if kind == "static":
        return (media, [media]) if media.is_file() else (None, [])
    if kind == "video":
        return None, [media] if media.is_file() else []
    for n in ("preview-composite.jpg", "preview-composite.png", "00-original.jpg", "00-original.png"):
        p = media / n
        if p.is_file() and p.stat().st_size:
            return p, [p]
    layers = sorted(p for p in media.iterdir() if p.is_file() and re.match(r"^0[1-8]-", p.name)
                    and p.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg", ".bmp", ".gif"))
    return None, layers if 2 <= len(layers) <= 8 else []


def picture(req, data, *, limit=384, hint=None, inputs=None):
    kind = req["kind"]
    original, sources = media_inputs(req) if inputs is None else inputs
    if original or not sources:
        return original
    # Keep the small v1 cache key compatible. Large derivatives live only in a
    # private staging directory and are moved to a single current.png.
    key = digest(kind, sources)
    data.mkdir(parents=True, exist_ok=True)
    target = data / (kind + "-" + key + ".png")
    if target.is_file() and target.stat().st_size:
        return target
    tmp = data / ("." + key + "." + str(os.getpid()) + ".tmp.png")
    stdin = subprocess.DEVNULL
    if hint is not None:
        # Exact open PNG revision; never decode the same video twice just to take color.
        hint.seek(0)
        stdin = hint
        cmd = ["magick", "-limit", "thread", "1", "PNG:-[0]", "-thumbnail", f"{limit}x{limit}>", "-strip", "PNG:-"]
    elif kind == "video":
        scale = f"scale=w='min(iw,{limit})':h='min(ih,{limit})':force_original_aspect_ratio=decrease"
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1",
               "-i", str(sources[0]), "-map", "0:v:0", "-an", "-sn", "-dn", "-vf", scale + ",thumbnail=12",
               "-frames:v", "1", "-threads", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1"]
    else:
        cmd = ["magick", "-limit", "thread", "1"]
        for layer in sources:
            cmd += ["(", str(layer) + "[0]", "-thumbnail", f"{limit}x{limit}>", "+repage", ")"]
        cmd += ["-background", "none", "-layers", "flatten", "-strip", "PNG:-"]
    try:
        with tmp.open("wb") as out:
            r = subprocess.run(cmd, timeout=30, check=False, stdin=stdin, stdout=out, stderr=subprocess.DEVNULL)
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


@contextlib.contextmanager
def current_guard(work, seq, unchanged):
    with gate(work):
        yield read(work).get("seq") == seq and unchanged()


def drain(fd):
    with contextlib.ExitStack() as handles:
        drain_requests(fd, handles)


def drain_requests(fd, handles):
    work, data = session()
    pinned = None
    last_seq, deadline, delay = None, 0, 0.2
    while True:
        req = read(work)
        seq = req.get("seq")
        if seq is None:
            return
        if seq != last_seq:
            last_seq, deadline, delay = seq, time.monotonic() + 60, 0.2
            handles.close()
            pinned = None
            if req.get("preview"):
                try:
                    inputs = media_inputs(req)
                    if inputs[1]:
                        source_kind = "lockscreen-png-v1:" + req["kind"]
                        key = digest(source_kind, inputs[1])
                        hold = managed.maintain(Path(req["preview"]), key, seq,
                            lambda stage: picture(req, stage, limit=2560, inputs=inputs),
                            lambda: current_guard(work, seq, lambda: digest(source_kind, inputs[1]) == key))
                        if hold is not None:
                            pinned = handles.enter_context(hold)
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass  # A broken image or unmanaged destination must not break the palette.
        if read(work).get("seq") != seq:
            continue  # a newer event arrived while rendering the lockscreen still
        retry = False
        try:
            require_disabled = bool(req.get("require_disabled", False))
            allow = policy(require_disabled=require_disabled) if req.get("palette", True) else False
            retry = allow is None
            if allow:
                image = picture(req, data, hint=pinned)
                if image is None and pinned is not None:
                    image = picture(req, data)  # optional preview cannot break palette-only fallback
                image = ipc_picture(image, data, work) if image else None
                if image:
                    current = msg("wallpaper-get")
                    if current is None:
                        retry = True
                    elif (current != str(image) or different_output(str(image))) and read(work).get("seq") == seq:
                        # Theme/renderer can change while FFmpeg prepares a poster.
                        allow = policy(require_disabled=require_disabled)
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
        if sys.argv[1:] == ["lockscreen-path"]:
            try:
                print(managed.preview_path())
            except ValueError as error:
                sys.exit(str(error))
        elif sys.argv[1:2] == ["_worker"] and len(sys.argv) == 3:
            drain(int(sys.argv[2]))
        elif len(sys.argv) in (4, 5) and sys.argv[1] == "submit":
            submit(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) == 5 else time.monotonic_ns())
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
