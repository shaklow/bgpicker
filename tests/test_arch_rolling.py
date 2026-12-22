import hashlib
import importlib.util
import re
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("rolling", Path(__file__).resolve().parents[1]/"packaging/arch/rolling.py")
roll = importlib.util.module_from_spec(spec)
spec.loader.exec_module(roll)

class Versions(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"src"
        self.root.mkdir()
        self.git("init","--initial-branch=umbriel-arm64")
        base=self.root/"packaging/arch";base.mkdir(parents=True)
        for name in ("PKGBUILD",*roll.FILES):
            (base/name).write_bytes((Path(roll.__file__).parent/name).read_bytes())
        self.base=self.commit("baseline")
    def git(self,*args):
        return subprocess.check_output(["git","-C",self.root,"-c","user.name=BgPicker Test","-c","user.email=ci@example.invalid",*args],stderr=subprocess.PIPE,text=True).strip()
    def commit(self,s):
        (self.root/"source").write_text(s)
        self.git("add",".");self.git("commit","-qm",s)
        return self.git("rev-parse","HEAD")
    def plan(self):
        return roll.planner(self.root,base=self.base)
    def test_source_only_change_rerun_merge_and_wrong_lineage(self):
        self.assertEqual(self.plan()["version"],"0.1.0.umbriel1-3")
        c=self.commit("ordinary source change"); self.assertEqual(self.plan()["commit"],c)
        self.assertEqual(self.plan(),self.plan())
        self.assertEqual(self.plan()["version"],"0.1.0.umbriel1-3.1")
        self.git("checkout","-qb","topic"); (self.root/"added").write_text("side")
        self.git("add","added");self.git("commit","-qm","side")
        self.git("checkout","-q",roll.BRANCH);self.git("merge","--no-ff","-qm","merge","topic")
        self.assertEqual(self.plan()["pkgrel"],"3.2")
        self.git("checkout","--orphan","other")
        self.commit("unrelated history")
        with self.assertRaises(ValueError):
            self.plan()
    def test_pinned_recipe_and_document_hashes(self):
        c=self.commit("source"); out=Path(self.tmp.name)/"out"
        # Uncommitted input is deliberately ignored by render.
        (self.root/roll.DIR/"USAGE.md").write_text("not committed")
        plan=self.plan(); digest="b"*64;roll.render(self.root,plan,out,digest)
        txt=(out/"PKGBUILD").read_text()
        self.assertIn("pkgrel=3.1\n",txt);self.assertIn("_commit="+c+"\n",txt)
        self.assertIn(digest,txt);self.assertNotEqual((out/"USAGE.md").read_text(),"not committed")
        for name in roll.FILES:self.assertIn(hashlib.sha256((out/name).read_bytes()).hexdigest(),txt)
        with self.assertRaises(ValueError):roll.render(self.root,plan,out,digest)
        with self.assertRaises(ValueError):roll.render(self.root,plan,out,"SKIP")
    def test_archive_identity_is_verified(self):
        p=Path(self.tmp.name)/"a.tar.gz";sha=self.base
        def make(comment):
            with tarfile.open(p,"w:gz",format=tarfile.PAX_FORMAT,pax_headers={"comment":comment}) as t:
                top=tarfile.TarInfo("bgpicker-"+sha);top.type=tarfile.DIRTYPE;t.addfile(top)
        make(sha);self.assertEqual(roll.archived_sha(p,sha), hashlib.sha256(p.read_bytes()).hexdigest())
        make("f"*40)
        with self.assertRaises(ValueError):roll.archived_sha(p,sha)

class PublishGuard(unittest.TestCase):
    def setUp(self):
        self.sha="b"*40;self.ver=roll.SERIES+"-3.2";self.tag=roll.PREFIX+self.ver
        self.plan={"commit":self.sha,"tag":self.tag,"version":self.ver,"distance":2}
        self.head={"type":"commit","sha":self.sha}
        self.ref={"ref":"refs/tags/"+self.tag,"object":self.head.copy()}
        self.release={"draft":False,"prerelease":True,"assets":[
            {"name":f"{roll.PKG}-{self.ver}-{arch}.pkg.tar.zst","size":17,"state":"uploaded","digest":"sha256:"+"d"*64}
            for arch in ("aarch64","x86_64")]}
        self.refs=[]
    def api(self,path):
        if path.startswith("git/ref/heads/"):return {"object":self.head}
        if path.startswith("git/matching-refs/"):return self.refs
        if path.startswith("releases/tags/"):return self.release
        self.fail(path)
    def gate(self):return roll.gate(self.plan,self.api)
    def test_stale_head_and_newer_existing_never_publish(self):
        self.assertEqual(self.gate(),"ready")
        self.head={"type":"commit","sha":"c"*40};self.assertEqual(self.gate(),"obsolete")
        self.head=self.ref["object"]
        self.refs=[{"ref":"refs/tags/"+roll.PREFIX+roll.SERIES+"-3.11","object":self.head}]
        self.assertEqual(self.gate(),"obsolete")
    def test_same_sha_noop_and_collisions_refused(self):
        self.refs=[self.ref];self.assertEqual(self.gate(),"published")
        self.ref["object"]={"type":"commit","sha":"c"*40}
        with self.assertRaises(ValueError):self.gate()
    def test_incomplete_same_tag_never_overwritten(self):
        self.refs=[self.ref];self.release["draft"]=True
        with self.assertRaises(ValueError):self.gate()
        self.release["draft"]=False;self.release["assets"].pop()
        with self.assertRaises(ValueError):self.gate()

if __name__=="__main__": unittest.main()
