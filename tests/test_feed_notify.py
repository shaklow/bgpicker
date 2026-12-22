"""Run the actual notification step, with an isolated fake destination client."""
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Handoff(unittest.TestCase):
    def setUp(self):
        self.workflow = (ROOT/".github/workflows/arch-package.yml").read_text()
        self.notify = self.workflow.split("  notify-feed:\n")[1]
        self.script = textwrap.dedent(self.notify.split("        run: |\n")[1])
        self.assertIn("needs.release-input.outputs.published == 'true'", self.notify)
        self.assertIn("published: ${{ steps.stage.outputs.published }}", self.workflow)
        self.assertIn("permissions: {}", self.notify)
        self.assertNotIn("uses:", self.notify)
        stage = (ROOT/"packaging/arch/stage-release.sh").read_text()
        self.assertGreater(stage.index("printf 'published=true"),stage.index('gh release edit "$tag" --draft=false'))

    def exercise(self, token, code):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            gh=d/"gh"; gh.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$CALL"\nexit "$EXIT"\n'); gh.chmod(0o755)
            record,summary=d/"call",d/"summary"
            env={"GH_TOKEN":token,"GITHUB_STEP_SUMMARY":str(summary),"GITHUB_RUN_ID":"12345",
                 "CALL":str(record),"EXIT":str(code),"PATH":f"{d}:/usr/bin:/bin"}
            r=subprocess.run(["bash","-c",self.script],env=env,capture_output=True,text=True,check=True)
            self.assertNotIn("fixture-secret",r.stdout+r.stderr+summary.read_text())
            if token:
                self.assertEqual(record.read_text().splitlines(),["api","--silent","--method","POST",
                    "repos/shaklow/my-arch-repo/actions/workflows/bgpicker-import.yml/dispatches",
                    "-f","ref=main","-f","inputs[source_run_id]=12345"])
            else: self.assertFalse(record.exists())
            return summary.read_text(),r.stdout

    def test_success(self):
        summary,log=self.exercise("fixture-secret",0)
        self.assertIn("Requested",summary); self.assertNotIn("::warning::",log)

    def test_absent_or_rejected_notification_preserves_tested_release(self):
        for token,code in [("",0),("fixture-secret",1)]:
            summary,log=self.exercise(token,code)
            self.assertIn("normal feed poll",summary); self.assertIn("::warning::",log)
