"""One private persistent still, independent of the Noctalia palette and compositor.

Never edits Noctalia, captures a screen, or uses any lock/suspend/authentication IPC.
The caller supplies the exact current-media renderer and an inter-process race check.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory


def modes():
    has_shell = shutil.which("noctalia") is not None
    palette = has_shell and os.environ.get("BGPICKER_NOCTALIA_SYNC", "1") != "0"
    lock = os.environ.get("BGPICKER_LOCKSCREEN_SYNC")
    return palette, (palette if lock is None else lock == "1")


def preview_path():
    override = os.environ.get("BGPICKER_LOCKSCREEN_DIR")
    if override is not None:
        root = Path(override)
        if not root.is_absolute() or ".." in root.parts:
            raise ValueError("BGPICKER_LOCKSCREEN_DIR must be an absolute dedicated directory")
    else:
        state = Path(os.environ.get("XDG_STATE_HOME") or "")
        if not state.is_absolute():
            state = Path.home() / ".local/state"
        root = state / "bgpicker/lockscreen"
    return root / "current.png"


@contextlib.contextmanager
def ownership(root):
    # A typo must never cause BgPicker to take over an existing folder of photos.
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = root.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("managed preview directory must be private, owned, and not a symlink")
    mark = root / ".bgpicker-lockscreen-v1"
    if not os.path.lexists(mark) and any(root.iterdir()) and not os.path.lexists(mark):
        raise ValueError("will not claim a nonempty preview directory")
    fd = os.open(mark, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_nlink != 1:
            raise ValueError("unexpected BgPicker lock file")
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def signature(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
        raise ValueError("will not replace a symlink or unmanaged special file")
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def still_png(image, dest):
    # Choose an actual raster decoder and feed it an already-open file, never a
    # filename expression. Brackets, quotes, double spaces and newlines are safe.
    formats = {"png": "png", "jpg": "jpeg", "jpeg": "jpeg", "webp": "webp", "gif": "gif",
               "bmp": "bmp", "jxl": "jxl", "avif": "avif", "heif": "heic", "heic": "heic", "exr": "exr"}
    fmt = formats.get(image.suffix.lower().lstrip("."))
    if not fmt:
        raise ValueError("unsupported lockscreen image")
    with image.open("rb") as src, dest.open("xb") as out:
        subprocess.run(["magick", "-limit", "thread", "1", "-limit", "memory", "192MiB", "-limit", "map", "512MiB",
                        fmt + ":-[0]", "-auto-orient", "-colorspace", "sRGB", "-strip",
                        "-define", "png:compression-level=2", "PNG:-"],
                       stdin=src, stdout=out, stderr=subprocess.DEVNULL, timeout=30, check=True)
    return dest


def maintain(target, key, seq, render, still_current):
    """Publish a whole decoded PNG or keep the last good one; return its pinned readable fd.

    still_current() also takes the request gate: no slower, superseded render can
    overwrite a newer choice. The folder lock orders writers across displays; the
    boot id makes monotonic sequence numbers comparable across sessions, not reboots.
    """
    if not target.is_absolute() or target.name != "current.png" or ".." in target.parts:
        raise ValueError("invalid managed preview path")
    info = target.parent / ".revision.json"
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        boot = None
    with ownership(target.parent):
        old = {}
        if os.path.lexists(info):
            signature(info)
            try:
                entry = json.loads(info.read_bytes())
                if isinstance(entry, dict):
                    old = entry
            except ValueError:
                pass
        if (boot and old.get("boot") == boot and isinstance(old.get("seq"), int)
                and old["seq"] > seq):
            return None
        sig = signature(target) if os.path.lexists(target) else None
        same = bool(sig and old.get("key") == key and old.get("output") == sig)
        # No large file writes, decode, or new inode when reapplying/restoring unchanged media.
        with TemporaryDirectory(prefix=".prepare-", dir=target.parent) as name:
            stage = Path(name)
            candidate = None if same else render(stage)
            if not same:
                if candidate is None:
                    return None
                if candidate.parent != stage:
                    candidate = still_png(candidate, stage / "converted.png")
                with candidate.open("rb") as f:
                    if f.read(8) != b"\x89PNG\r\n\x1a\n":
                        raise ValueError("incomplete lock preview")
                    os.fchmod(f.fileno(), 0o600)
                    os.fsync(f.fileno())
            with still_current() as newest:
                if not newest:
                    return None
                if not same:
                    os.replace(candidate, target)
                    sig = signature(target)
                stamp = {"key": key, "boot": boot, "seq": seq, "output": sig}
                if old != stamp:
                    tmp = stage / "revision"
                    tmp.write_text(json.dumps(stamp))
                    tmp.chmod(0o600)
                    os.replace(tmp, info)
                # Keep this exact revision while deriving the small palette poster,
                # even if another display atomically replaces the public filename.
                return target.open("rb")
