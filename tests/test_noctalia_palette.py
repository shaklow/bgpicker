"""Regression tests for original paths, media posters and external-only IPC policy."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "noctalia_palette.py"

MOCK = '''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
p = Path(os.environ["FAKE_NOCTALIA"])
if (p/"offline").exists(): sys.exit(1)
cmd, *args = sys.argv[2:]
if cmd == "config-get":
    print((p/("enabled" if args == ["wallpaper.enabled"] else "source")).read_text())
elif cmd == "color-scheme-get":
    print((p/"scheme").read_text())
elif cmd == "wallpaper-get":
    f = p/("override" if args and (p/"override").exists() else "current")
    print(f.read_text() if f.exists() else "")
elif cmd == "wallpaper-set" and len(args) == 1:
    assert Path(args[0]).is_absolute() and Path(args[0]).is_file(), args
    (p/"current").write_text(args[0])
    (p/"override").unlink(missing_ok=True)
    with (p/"history").open("a") as f: f.write(json.dumps(args) + "\\n")
    print("ok")
else: sys.exit(2)
'''


class PaletteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.runtime = self.d / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.bin = self.d / "bin"
        self.bin.mkdir()
        executable = self.bin / "noctalia"
        executable.write_text(MOCK)
        executable.chmod(0o755)
        self.env = dict(os.environ, HOME=str(self.d), XDG_RUNTIME_DIR=str(self.runtime),
                        XDG_STATE_HOME=str(self.d / "state"), WAYLAND_DISPLAY="wayland-test",
                        FAKE_NOCTALIA=str(self.d), PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        BGPICKER_NOCTALIA_SYNC="1", BGPICKER_LOCKSCREEN_SYNC="0")
        self.set_policy()
        self.blue = self.d / "blue [one] $accent;test.png"
        self.red = self.d / "red.png"
        shutil.copyfile(ROOT/"tests/fixtures/blue.png", self.blue)
        shutil.copyfile(ROOT/"tests/fixtures/red-green.png", self.red)

    def set_policy(self, enabled="false", source="'wallpaper'", scheme="wallpaper m3-content"):
        for name, text in (("enabled", enabled), ("source", source), ("scheme", scheme)):
            (self.d/name).write_text(text)

    def send(self, kind, path, seq, *, require_disabled=False):
        env = dict(self.env)
        if require_disabled:
            env["BGPICKER_NOCTALIA_REQUIRE_DISABLED"] = "1"
        else:
            env.pop("BGPICKER_NOCTALIA_REQUIRE_DISABLED", None)
        subprocess.run([sys.executable, str(HELPER), "submit", kind, str(path), str(seq)],
                       env=env, check=True, timeout=4)

    def history(self):
        f = self.d / "history"
        return [json.loads(s)[0] for s in f.read_text().splitlines()] if f.exists() else []

    def wait(self, predicate):
        for _ in range(180):
            if predicate():
                return
            time.sleep(.05)
        self.fail("timeout; history=" + str(self.history()))

    def quiesce(self):
        import fcntl
        def unlocked():
            for lock in self.runtime.glob("bgpicker-noctalia-*/worker"):
                with lock.open("a+b") as f:
                    try:
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        return False
            return True
        self.wait(unlocked)

    def test_real_absolute_filename_single_argument_and_dedup(self):
        self.send("static", self.blue, 101)
        self.wait(lambda: self.history() == [str(self.blue)])
        self.send("static", self.blue, 102)
        self.quiesce()
        self.assertEqual(self.history(), [str(self.blue)])

    def test_lossy_whitespace_uses_original_image_under_unambiguous_alias(self):
        media = self.d / "white  space\nand tab\t.png"
        shutil.copyfile(self.blue, media)
        self.send("static", media, 1)
        self.wait(lambda: bool(self.history()))
        alias = Path(self.history()[0])
        self.assertTrue(alias.is_symlink())
        self.assertEqual(alias.resolve(), media)
        self.assertNotIn("  ", str(alias))
        self.assertNotIn("\n", str(alias))
        self.assertNotIn("\t", str(alias))
        self.send("static", media, 2)
        self.quiesce()
        self.assertEqual(self.history(), [str(alias)])

    def test_default_matches_but_preexisting_monitor_override_is_refreshed(self):
        umbriel = self.bin/"umbriel"
        umbriel.write_text("#!/usr/bin/env python3\nprint(" + repr('[{"name":"DP-1","enabled":true}]') + ")\n")
        umbriel.chmod(0o755)
        (self.d/"current").write_text(str(self.blue))
        (self.d/"override").write_text(str(self.red))
        self.send("static", self.blue, 1)
        self.wait(lambda: self.history() == [str(self.blue)])
        self.assertFalse((self.d/"override").exists())
        self.send("static", self.blue, 2)
        self.quiesce()
        self.assertEqual(self.history(), [str(self.blue)])

    def test_late_start_and_quick_switch_never_restores_old_request(self):
        (self.d/"offline").touch()
        self.send("static", self.blue, 100)
        self.send("static", self.red, 102)
        self.send("static", self.blue, 101)
        (self.d/"offline").unlink()
        self.wait(lambda: self.history() == [str(self.red)])
        self.quiesce()

    def test_fixed_themes_and_active_presets_untouched(self):
        policies = [("true", '"builtin"', "builtin Noctalia"),
                    ("false", '"builtin"', "builtin Noctalia"),
                    ("false", '"wallpaper"', "builtin Noctalia")]
        for idx, settings in enumerate(policies):
            self.set_policy(*settings)
            self.send("static", self.blue, idx+1)
            self.quiesce()
        self.assertEqual(self.history(), [])

    def test_shell_wallpaper_enabled_syncs_for_native_but_waits_for_swaybg(self):
        self.set_policy("true", "wallpaper", "wallpaper m3-content")
        # Start the detached worker offline without require_disabled, then overwrite
        # with a newer swaybg request while Noctalia is still offline to prove the
        # worker reads require_disabled from request.json instead of its own env.
        (self.d/"offline").touch()
        self.send("static", self.red, 1, require_disabled=False)
        self.send("static", self.blue, 2, require_disabled=True)
        (self.d/"offline").unlink()
        self.quiesce()
        self.assertEqual(self.history(), [])
        # A native bottom-layer request syncs even when wallpaper.enabled is true.
        self.send("static", self.blue, 3, require_disabled=False)
        self.wait(lambda: self.history() == [str(self.blue)])
        self.quiesce()

    def test_absent_shell_or_opt_out_no_worker(self):
        self.env["BGPICKER_NOCTALIA_SYNC"] = "0"
        self.send("static", self.blue, 1)
        self.env["BGPICKER_NOCTALIA_SYNC"] = "1"
        self.env["PATH"] = str(self.d / "empty")
        self.send("static", self.blue, 2)
        self.assertEqual(list(self.runtime.iterdir()), [])

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg not installed")
    def test_video_poster_is_one_stable_image(self):
        video = self.d/"wall video.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","color=green:s=64x64:r=12",
                        "-t","1","-c:v","mpeg4","-threads","1",str(video)], check=True)
        self.send("video", video, 1)
        self.wait(lambda: bool(self.history()))
        poster = Path(self.history()[0])
        self.assertEqual(poster.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        stamp = poster.stat().st_mtime_ns
        self.send("video", video, 2)
        self.quiesce()
        self.assertEqual(self.history(), [str(poster)])
        self.assertEqual(poster.stat().st_mtime_ns, stamp)

    @unittest.skipUnless(shutil.which("magick"), "ImageMagick not installed")
    def test_layered_poster_includes_foreground_and_honors_scene_preview(self):
        scene = self.d/"scene with spaces"; scene.mkdir()
        for name,color in (("01-base.png","blue"),("02-front.png","red")):
            subprocess.run(["magick","-size","32x32","xc:"+color,str(scene/name)],check=True)
        self.send("layered", scene, 1)
        self.wait(lambda: bool(self.history()))
        result = subprocess.check_output(["magick",self.history()[0],"-depth","8","rgb:-"])
        self.assertEqual(result[:3],bytes([255,0,0]))
        preview = scene/"preview-composite.jpg"
        subprocess.run(["magick","-size","32x32","xc:yellow",str(preview)],check=True)
        self.send("layered", scene, 2)
        self.wait(lambda: self.history()[-1] == str(preview))
        self.quiesce()
