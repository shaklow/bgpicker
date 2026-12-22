"""Exercise the public path command and actual detached session worker in private homes."""
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import test_noctalia_palette as palette_fixture

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("magick"), "ImageMagick required")
class LockPreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.run = self.d / "runtime"
        self.bin = self.d / "bin"
        self.run.mkdir(mode=0o700); self.bin.mkdir()
        self.env = dict(os.environ, HOME=str(self.d), XDG_RUNTIME_DIR=str(self.run),
                        XDG_CONFIG_HOME=str(self.d/"config"), XDG_STATE_HOME=str(self.d/"state with spaces"),
                        WAYLAND_DISPLAY="wayland-test", BGPICKER_NOCTALIA_SYNC="0",
                        BGPICKER_LOCKSCREEN_SYNC="1", PATH=str(self.bin)+os.pathsep+os.environ["PATH"],
                        PYTHONDONTWRITEBYTECODE="1")
        self.env.pop("BGPICKER_LOCKSCREEN_DIR", None)
        self.target = self.d/"state with spaces/bgpicker/lockscreen/current.png"

    def path(self, check=True, launch=None):
        return subprocess.run([str(launch or ROOT/"bgpicker.sh"), "lockscreen-path"],
                              env=self.env, text=True, capture_output=True, check=check)

    def wait(self, pred):
        for _ in range(350):
            if pred(): return
            time.sleep(.025)
        self.fail("timed out waiting for the isolated preview worker")

    def send(self, kind, path, seq, *, settle=True):
        subprocess.run([sys.executable, str(ROOT/"noctalia_palette.py"), "submit", kind, str(path), str(seq)],
                       env=self.env, timeout=5, check=True)
        if settle:
            def idle():
                for p in self.run.glob("bgpicker-noctalia-*/worker"):
                    with p.open("rb") as f:
                        try:
                            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError: return False
                return True
            self.wait(idle)

    def solid(self, path, color, size="91x65"):
        subprocess.run(["magick","-size",size,"xc:"+color,str(path)],check=True)
        return path

    def rgba(self, path):
        return subprocess.check_output(["magick",str(path),"-depth","8","rgba:-"])

    def geometry(self, path):
        return subprocess.check_output(["magick","identify","-format","%wx%h",str(path)], text=True)

    def test_public_path_is_absolute_side_effect_free_and_configurable(self):
        self.assertEqual(self.path().stdout.strip(), str(self.target))
        self.assertFalse(self.target.parent.exists())
        other = self.d/"private snapshots"
        self.env["BGPICKER_LOCKSCREEN_DIR"] = str(other)
        link = self.bin/"bgpicker"
        link.symlink_to(ROOT/"bgpicker.sh")
        self.assertEqual(self.path(launch=link).stdout.strip(), str(other/"current.png"))
        self.assertFalse(other.exists())
        # Same layout as makepkg: no checkout or bgpickerctl is needed for this query.
        staged=self.d/"prefix/usr"; (staged/"bin").mkdir(parents=True)
        assets=staged/"share/bgpicker"; assets.mkdir(parents=True)
        shutil.copy2(ROOT/"bgpicker.sh", staged/"bin/bgpicker")
        for name in ("noctalia_palette.py","lockscreen_preview.py"):
            shutil.copy2(ROOT/name,assets/name)
        self.assertEqual(self.path(launch=staged/"bin/bgpicker").stdout.strip(),str(other/"current.png"))
        self.env["BGPICKER_LOCKSCREEN_DIR"] = "relative/path"
        self.assertNotEqual(self.path(check=False).returncode, 0)

    def test_static_original_pixels_spaces_dedup_atomic_restore_and_last_good(self):
        source = self.solid(self.d/"红 [a]  tab\t.jpg","red","817x613")
        self.send("static",source,100)
        self.assertEqual(self.geometry(self.target),"817x613")
        self.assertEqual(self.rgba(self.target),self.rgba(source))
        self.assertEqual(self.target.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.target.parent.stat().st_mode & 0o777,0o700)
        previous = self.target.stat()
        self.send("static",source,101)
        self.assertEqual(self.target.stat().st_ino,previous.st_ino)
        self.assertEqual(self.target.stat().st_mtime_ns,previous.st_mtime_ns)
        old = self.target.read_bytes()
        with self.target.open("rb") as open_reader:
            blue = self.solid(self.d/"blue.png","blue","74x68")
            self.send("static",blue,104)
            self.assertEqual(open_reader.read(),old)
            self.assertEqual(self.rgba(self.target),self.rgba(blue))
        self.env["WAYLAND_DISPLAY"]="wayland-after-relogin"
        self.send("static",source,103)  # late worker from another display
        self.assertEqual(self.geometry(self.target),"74x68")
        blue.unlink()
        self.assertEqual(self.geometry(self.target),"74x68")
        bad=self.d/"bad.png"; bad.write_bytes(b"not an image")
        self.send("static",bad,106)
        self.assertEqual(self.geometry(self.target),"74x68")
        self.send("static",source,107)
        self.assertEqual(self.geometry(self.target),"817x613")
        self.assertEqual(list(self.target.parent.glob(".prepare-*")),[])

    def test_newer_switch_wins_before_an_inflight_older_render_can_publish(self):
        import ctypes
        import struct
        seed=self.solid(self.d/"initial.png","yellow")
        red=self.solid(self.d/"slow.png","red","81x37")
        blue=self.solid(self.d/"latest.png","blue","55x41")
        self.send("static",seed,100)
        # Observe only completed renames in our private disposable state directory.
        libc=ctypes.CDLL(None,use_errno=True)
        fd=libc.inotify_init1(os.O_CLOEXEC|os.O_NONBLOCK)
        if fd<0: self.skipTest("inotify unavailable for isolated atomic-write observation")
        self.addCleanup(os.close,fd)
        self.assertGreaterEqual(libc.inotify_add_watch(fd,os.fsencode(self.target.parent),0x80),0)
        entered=self.d/"render started"; release=self.d/"let first render finish"
        self.env.update(ENTERED=str(entered),RELEASE=str(release),ACTUAL_MAGICK=shutil.which("magick"))
        gate=self.bin/"magick"
        gate.write_text("""#!/usr/bin/env python3
import os,sys,time
from pathlib import Path
try:
    with Path(os.environ['ENTERED']).open('x'): pass
except FileExistsError:
    pass
else:
    for _ in range(400):
        if Path(os.environ['RELEASE']).exists(): break
        time.sleep(.02)
    else: sys.exit(3)
os.execv(os.environ['ACTUAL_MAGICK'],[os.environ['ACTUAL_MAGICK'],*sys.argv[1:]])
""");gate.chmod(0o755)
        self.send("static",red,101,settle=False)
        try:
            self.wait(entered.exists)
            self.send("static",blue,102,settle=False)
            self.assertEqual(self.rgba(self.target),self.rgba(seed))
        finally:
            release.touch()
        self.wait(lambda:self.geometry(self.target)=="55x41")
        self.assertEqual(self.rgba(self.target),self.rgba(blue))
        events=bytearray()
        while True:
            try: events.extend(os.read(fd,65536))
            except BlockingIOError: break
        names=[]; off=0
        while off < len(events):
            _,_,_,length=struct.unpack_from("iIII",events,off)
            names.append(bytes(events[off+16:off+16+length]).split(b"\0")[0])
            off+=16+length
        self.assertEqual(names.count(b"current.png"),1,names)

    def test_early_login_noctalia_offline_does_not_delay_local_preview(self):
        shell=self.bin/"noctalia";shell.write_text(palette_fixture.MOCK);shell.chmod(0o755)
        self.env.update(FAKE_NOCTALIA=str(self.d),BGPICKER_NOCTALIA_SYNC="1")
        self.env.pop("BGPICKER_LOCKSCREEN_SYNC")
        offline=self.d/"offline";offline.touch()
        (self.d/"enabled").write_text("false");(self.d/"source").write_text("builtin")
        img=self.solid(self.d/"early-login.png","blue","83x57")
        try:
            self.send("static",img,1,settle=False)
            self.wait(self.target.is_file)
            self.assertEqual(self.geometry(self.target),"83x57")
            self.assertFalse((self.d/"history").exists())
        finally:
            offline.unlink(missing_ok=True)
        self.send("static",img,2)
        self.assertFalse((self.d/"history").exists())

    def test_never_claim_user_folder_or_follow_destination_symlink(self):
        source = self.solid(self.d/"source.png","blue")
        custom = self.d/"my real photos"; custom.mkdir(mode=0o700)
        marker = custom/"current.png"; marker.write_bytes(b"keep my wallpaper")
        self.env["BGPICKER_LOCKSCREEN_DIR"]=str(custom)
        self.send("static",source,1)
        self.assertEqual(marker.read_bytes(),b"keep my wallpaper")
        self.assertEqual(list(custom.iterdir()),[marker])
        self.env.pop("BGPICKER_LOCKSCREEN_DIR")
        self.send("static",source,2)
        self.target.unlink(); self.target.symlink_to(marker)
        self.send("static",source,3)
        self.assertEqual(marker.read_bytes(),b"keep my wallpaper")
        self.assertTrue(self.target.is_symlink())

    def test_layered_composite_and_preferred_scene_preview(self):
        scene=self.d/"layered scene"; scene.mkdir()
        self.solid(scene/"01-base.png","blue","620x430")
        front=self.solid(scene/"02-front.png","red","620x430")
        self.send("layered",scene,3)
        self.assertEqual(self.geometry(self.target),"620x430")
        self.assertEqual(self.rgba(self.target),self.rgba(front))
        selected=self.solid(scene/"preview-composite.jpg","purple","704x302")
        self.send("layered",scene,4)
        self.assertEqual(self.geometry(self.target),"704x302")
        self.assertEqual(self.rgba(self.target),self.rgba(selected))

    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg required")
    def test_video_single_decoding_stable_full_poster_and_independent_fixed_theme(self):
        feed=self.d/"clip [blue] 1.mp4"; real=shutil.which("ffmpeg")
        subprocess.run([real,"-v","error","-f","lavfi","-i","color=blue:s=800x448:r=12",
                        "-t","1","-c:v","mpeg4","-threads","1",str(feed)],check=True)
        count=self.d/"decodes"; wrapper=self.bin/"ffmpeg"
        wrapper.write_text('#!/bin/sh\nprintf "decode\\n" >> "$COUNT"\nexec "$FF_SOURCE" "$@"\n'); wrapper.chmod(0o755)
        noct=self.bin/"noctalia"; noct.write_text(palette_fixture.MOCK); noct.chmod(0o755)
        self.env.update(COUNT=str(count),FF_SOURCE=real,FAKE_NOCTALIA=str(self.d),BGPICKER_NOCTALIA_SYNC="1")
        self.env.pop("BGPICKER_LOCKSCREEN_SYNC")  # default on with Noctalia installed
        for k,v in (("enabled","false"),("source","wallpaper"),("scheme","wallpaper m3-content")):
            (self.d/k).write_text(v)
        self.send("video",feed,1)
        self.assertEqual(self.geometry(self.target),"800x448")
        palette=Path((self.d/"current").read_text())
        self.assertNotEqual(palette,self.target); self.assertEqual(self.geometry(palette),"384x215")
        inode=self.target.stat().st_ino
        self.send("video",feed,2)
        self.assertEqual(self.target.stat().st_ino,inode)
        self.assertEqual(count.read_text().splitlines(),["decode"])
        for k,v in (("source","builtin"),("scheme","builtin Noctalia")):
            (self.d/k).write_text(v)
        custom_cfg=self.d/"config/noctalia/config.toml"; custom_cfg.parent.mkdir(parents=True)
        unchanged=b'[lockscreen]\nwallpaper = "/my/custom.png"\n'; custom_cfg.write_bytes(unchanged)
        red=self.solid(self.d/"other red.png","red","51x33")
        self.send("static",red,3)
        self.assertEqual(self.geometry(self.target),"51x33")
        self.assertEqual(Path((self.d/"current").read_text()),palette)
        self.assertEqual(custom_cfg.read_bytes(),unchanged)
        self.env["BGPICKER_NOCTALIA_SYNC"]="0"  # legacy opt-out still disables both by default
        self.send("video",feed,4)
        self.assertEqual(self.geometry(self.target),"51x33")
        self.env["BGPICKER_LOCKSCREEN_SYNC"]="0"
        self.send("video",feed,5)
        self.assertEqual(self.geometry(self.target),"51x33")
