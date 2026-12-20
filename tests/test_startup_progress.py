"""The lines a starting service prints about its progress, which the Mac app's starting page reads.

StartingView.swift (StartupOutputReader) turns "\\r[scan] N/M files..." on stderr into its progress bar, and
"[init] parsing local logs" / "[init] N files in" into its stages. This pins that format from the Python side;
tests/MacNativeRegression.swift pins the reader.
"""
import contextlib
import io
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import dashboard as D
import diagnostics as DG
import parser as P


class StartupProgressLines(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="startup-progress-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        patches = [
            patch.dict(D._state, {"files": {}, "version": D.CACHE_VERSION}),
            patch.dict(D._meta, D._meta.copy()), patch.dict(D._dirty, {"v": False}),
            patch.dict(D._grew, {"v": False, "saved": 0}), patch.dict(D._gen, D._gen.copy()),
            patch.dict(D._cache_error, {"v": None}),
            patch.object(D, "CACHE_PATH", str(self.root / "cache.json")),
            patch.object(DG, "tracker", DG.DiagnosticsTracker()),
            patch.object(P, "_copilot_project_map", return_value={}),
            patch.object(P, "_vscode_thread_owners", return_value={}),
            patch.object(D, "_peer_items", return_value=[]),
            patch.object(D, "_local_id", return_value="fixture-device"),
            patch.object(D, "_devices_meta", return_value=[]),
            patch.object(D, "_context_files", return_value=[]),
            patch.object(D, "_installed", return_value=[]),
            patch.object(D, "_mcp_servers", return_value={})]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_verbose_refresh_reports_each_fifth_log_and_the_last(self):
        logs = []
        for index in range(7):
            path = self.root / f"session-{index}.jsonl"
            path.write_text("", encoding="utf-8")
            logs.append(("claude", str(path), None))
        with patch.object(P, "discover", return_value=logs), contextlib.redirect_stderr(io.StringIO()) as err:
            D.refresh(verbose=True)
        output = err.getvalue()
        # Carriage returns, so a terminal rewrites one line; the app splits on them.
        self.assertEqual(re.findall(r"\r\[scan\] (\d+)/(\d+) files\.\.\.", output), [("1", "7"), ("6", "7"), ("7", "7")])

    def test_a_quiet_refresh_prints_no_progress(self):
        path = self.root / "session.jsonl"
        path.write_text("", encoding="utf-8")
        with patch.object(P, "discover", return_value=[("claude", str(path), None)]), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            D.refresh()
        self.assertNotIn("[scan]", err.getvalue())

    def test_startup_stage_lines_keep_their_wording(self):
        source = (Path(D.__file__).resolve()).read_text(encoding="utf-8")
        self.assertIn('"[init] parsing local logs', source)
        self.assertIn("[init] {_meta['files']} files in ", source)


if __name__ == "__main__":
    unittest.main()
