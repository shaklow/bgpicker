"""Run the real user-facing installer/uninstaller against disposable XDG directories."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINS = ("bgpickerctl", "bgpicker-daemon", "bgpicker-picker", "bgpicker-splash", "bgpicker-layered")

class Deployment(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.repo, self.home = t / "checkout with spaces", t / "home"
        self.bin = self.home / ".local/bin"
        self.cfg = self.home / ".config"
        self.env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.cfg),
                        XDG_BIN_HOME=str(self.bin), XDG_STATE_HOME=str(t/"state"), XDG_CACHE_HOME=str(t/"cache"))
        self.env.pop("WAYLAND_DISPLAY",None)
        (self.repo / "target/release").mkdir(parents=True)
        for name in ("deploy.sh","uninstall.sh","config.example.toml"):
            shutil.copy2(ROOT/name, self.repo/name)
        for name in BINS:
            p=self.repo/"target/release"/name
            p.write_text("#!/bin/sh\nexit 0\n")
            p.chmod(0o755)
        self.settings={}
        for name, body in [("umbriel/config.toml",'[general]\nautostart = ["noctalia"]\n'),
                           ("noctalia/config.toml",'[wallpaper]\nenabled = true\n'),
                           ("niri/config.kdl","// unrelated\n")]:
            p=self.cfg/name
            p.parent.mkdir(parents=True)
            p.write_text(body)
            self.settings[p]=body

    def invoke(self,script,*args,ok=True):
        r=subprocess.run([str(self.repo/script),*args],env=self.env,text=True,capture_output=True)
        if ok: self.assertEqual(r.returncode,0,r.stderr+r.stdout)
        return r

    def test_preview_and_preflight_change_nothing(self):
        for flag in ("--dry-run","--check-only"):
            self.invoke("deploy.sh","--skip-build",flag)
            self.assertFalse(self.bin.exists())
            self.assertFalse((self.cfg/"bgpicker").exists())
        for p,body in self.settings.items(): self.assertEqual(p.read_text(),body)

    def test_install_twice_and_uninstall_preserve_user_files(self):
        self.bin.mkdir(parents=True)
        foreign=self.bin/"bgpicker-picker"
        foreign.write_text("existing user executable")
        unrelated=self.bin/"bgpicker-splash"
        unrelated.symlink_to(foreign)
        self.invoke("deploy.sh","--skip-build")
        custom=self.cfg/"bgpicker/config.toml"
        custom.write_text("[video]\nhw_accel='software'\n")
        self.invoke("deploy.sh","--skip-build","--no-start")
        self.assertEqual(custom.read_text(),"[video]\nhw_accel='software'\n")
        self.assertEqual((self.bin/"bgpickerctl").resolve(),self.repo/"target/release/bgpickerctl")
        self.assertEqual(foreign.read_text(),"existing user executable")
        self.assertEqual(unrelated.resolve(),foreign)
        photo=self.repo/"wallpapers/photo.png"
        photo.write_bytes(b"mine")
        self.invoke("uninstall.sh","--dry-run")
        self.assertTrue((self.bin/"bgpickerctl").exists())
        self.invoke("uninstall.sh","-y")
        self.assertFalse((self.bin/"bgpickerctl").is_symlink())
        self.assertTrue(custom.exists())
        self.invoke("uninstall.sh","-y","--purge-data")
        self.assertFalse(custom.exists())
        self.assertTrue(photo.exists())
        self.assertTrue(unrelated.is_symlink())
        for p,body in self.settings.items(): self.assertEqual(p.read_text(),body)

    def test_refuse_live_start_outside_umbriel(self):
        self.assertNotEqual(self.invoke("deploy.sh","--skip-build","--start",ok=False).returncode,0)
