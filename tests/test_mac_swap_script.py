"""The macOS one-click update's swap helper (SelfUpdate.swapScript), run for real against stand-in bundles.

The script is taken from the Swift source as the app writes it, with `open` replaced by a stub on PATH, so each
path that moves the user's app is exercised: success, an app that won't open, a failed move and an app that never
quits. The user must always be left with an app at the original path."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "macos" / "AgentTelemetryMac" / "Sources" / "AgentTelemetryMac" / "SelfUpdate.swift"


def swap_script():
    text = SOURCE.read_text(encoding="utf-8")
    body = text.split('static let swapScript = """\n', 1)[1].split('    """', 1)[0]
    lines = [line[4:] if line.startswith("    ") else line for line in body.splitlines()]
    return "\n".join(lines).replace("\\(resumeArgument)", "--resume-monitoring") + "\n"


@unittest.skipIf(sys.platform == "win32", "the helper is a /bin/sh script for macOS")
class SwapScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="at swap '"))  # a space and a quote in every path
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        stub = self.bin / "open"
        stub.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$OPEN_LOG"\nexit "${OPEN_RC:-0}"\n')
        stub.chmod(0o755)
        self.app = self.tmp / "Agent Telemetry.app"
        self.staged = self.tmp / ".Agent Telemetry.update"
        self.backup = self.tmp / ".Agent Telemetry.previous"
        self.support = self.tmp / "support"
        self.support.mkdir()
        self.app.mkdir()
        (self.app / "version").write_text("old")
        self.staged.mkdir()
        (self.staged / "version").write_text("new")
        self.log = self.tmp / "opened.log"

    def run_script(self, pid="999999", open_rc=0, resume="1", script=None):
        path = self.tmp / "at-update-test.sh"
        path.write_text(script or swap_script())
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
                   OPEN_LOG=str(self.log), OPEN_RC=str(open_rc))
        done = subprocess.run(["/bin/sh", str(path), pid, str(self.app), str(self.staged), str(self.backup),
                               resume, str(self.support)], env=env, timeout=60)
        self.assertFalse(path.exists(), "the helper removes itself")
        return done.returncode

    def opened(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def result(self):
        file = self.support / "native-update-result.json"
        return file.read_text() if file.exists() else None

    def test_success_swaps_opens_the_new_app_and_keeps_nothing(self):
        self.run_script()
        self.assertEqual((self.app / "version").read_text(), "new")
        self.assertFalse(self.staged.exists())
        self.assertFalse(self.backup.exists())
        self.assertIsNone(self.result())
        self.assertEqual(self.opened(), [f"{self.app} --args --resume-monitoring"])

    def test_without_monitoring_it_opens_plainly(self):
        self.run_script(resume="0")
        self.assertEqual(self.opened(), [str(self.app)])

    def test_an_app_that_will_not_open_puts_the_old_one_back_and_reports(self):
        self.run_script(open_rc=1)
        self.assertEqual((self.app / "version").read_text(), "old")
        self.assertFalse(self.staged.exists())
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.result(), '{"state":"failed"}')
        self.assertEqual(len(self.opened()), 2, "the old app is opened again after the new one failed")

    def test_a_failed_move_keeps_the_old_app_in_place(self):
        (self.staged / "version").unlink()
        self.staged.rmdir()  # nothing to move in: the second move fails
        self.run_script()
        self.assertEqual((self.app / "version").read_text(), "old")
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.result(), '{"state":"failed"}')

    def test_an_app_that_never_quits_is_left_alone(self):
        script = re.sub(r'-gt 6000', '-gt 3', swap_script())
        self.assertNotEqual(script, swap_script(), "the wait limit moved; update this test")
        self.run_script(pid=str(os.getpid()), script=script)
        self.assertEqual((self.app / "version").read_text(), "old")
        self.assertFalse(self.staged.exists(), "the staged copy is cleaned up")
        self.assertEqual(self.result(), '{"state":"failed"}')
        self.assertEqual(self.opened(), [], "nothing is opened while the app still runs")


if __name__ == "__main__":
    unittest.main()
