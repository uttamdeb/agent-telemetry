"""Claude Desktop on the user's own API key: its entrypoint label and its own data folder."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dashboard as D
import parser as P

SID = "12345678-1234-1234-1234-123456789abc"


def transcript(path, entrypoint):
    path.parent.mkdir(parents=True, exist_ok=True)
    common = {"sessionId": SID, "entrypoint": entrypoint, "cwd": "/fixture/scratch", "version": "2.1.353"}
    rows = [{"type": "user", "uuid": "u1", "timestamp": "2026-12-26T10:00:00Z",
             "message": {"role": "user", "content": "An invented prompt"}, **common},
            {"type": "assistant", "uuid": "a1", "requestId": "r1", "timestamp": "2026-12-26T10:00:05Z",
             "message": {"id": "m1", "role": "assistant", "model": "claude-opus-5-6",
                         "content": [{"type": "text", "text": "An invented reply"}],
                         "usage": {"input_tokens": 100, "output_tokens": 20}}, **common}]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return str(path)


def payload(files, peers=()):
    with ExitStack() as stack:
        for mock in (patch.dict(D._state, {"files": files}),
                     patch.object(D, "_peer_items", return_value=list(peers)),
                     patch.object(D, "_local_id", return_value="local"),
                     patch.object(D, "_devices_meta", return_value=[]),
                     patch.object(D, "_mcp_servers", return_value=[]),
                     patch.object(D, "_codex_config", return_value={"effort": None}),
                     patch.object(D, "_context_files", return_value=[]),
                     patch.object(D, "_installed", return_value=[]),
                     patch.object(D.SN, "availability", return_value=(False, "Fixture"))):
            stack.enter_context(mock)
        return D.build_payload()


class ClaudeDesktopModeTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="telemetry-desktop-test-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def parsed(self, entrypoint):
        path = transcript(self.root / "project" / f"{SID}.jsonl", entrypoint)
        return path, P.update_file(None, "claude", path, None, {})

    def surfaces(self, answer):
        return ({r["ide"] for r in answer["records"]}, {s["ide"] for s in answer["sessions"]})

    def test_both_modes_are_claude_desktop_and_stay_claude_code_usage(self):
        for entrypoint in ("claude-desktop", "claude-desktop-3p"):
            path, agg = self.parsed(entrypoint)
            answer = payload({path: agg})
            self.assertEqual(self.surfaces(answer), ({"Claude Desktop"}, {"Claude Desktop"}), entrypoint)
            self.assertEqual({r["source"] for r in answer["records"]}, {"claude"})
            self.assertEqual(answer["sessions"][0]["entry"], entrypoint)      # the raw value stays readable

    def test_a_session_read_before_the_label_existed_is_corrected_without_a_reparse(self):
        path, agg = self.parsed("claude-desktop-3p")
        agg["sessions"][0]["ide"] = "claude-desktop-3p"
        self.assertEqual(self.surfaces(payload({path: agg})), ({"Claude Desktop"}, {"Claude Desktop"}))
        self.assertEqual(agg["sessions"][0]["ide"], "claude-desktop-3p", "The ledger itself is never rewritten")

    def test_another_device_on_an_older_version_is_corrected_too(self):
        path, agg = self.parsed("claude-desktop-3p")
        agg.update(ide="claude-desktop-3p", _device="peer")
        agg["sessions"][0]["ide"] = "claude-desktop-3p"
        self.assertEqual(self.surfaces(payload({}, [("peer:peer:" + path, agg)])),
                         ({"Claude Desktop"}, {"Claude Desktop"}))

    def test_other_labels_and_unknown_surfaces_pass_through_unchanged(self):
        for name in ("VS Code", "VS Code Insiders", "Codex Desktop", "Copilot CLI", "CLI", "Personal agent",
                     "sdk-cli", "a-new-host", "", None):
            self.assertEqual(P.ide_label(name), name)
        for name in set(P.IDE_FROM_ENTRY.values()) | set(P.IDE_FIXED.values()):
            self.assertEqual(P.ide_label(name), name)

    def test_agent_mode_is_discovered_in_both_data_folders(self):
        support = os.path.join(P.HOME, "Library", "Application Support")
        moved = [g.replace(support, str(self.root), 1) for g in P.CLAUDE_DESKTOP_GLOBS if g.startswith(support + os.sep)]
        self.assertEqual(len(moved), 2)
        expected = [transcript(self.root / folder / "local-agent-mode-sessions" / "org" / "account" / "local_one"
                               / ".claude" / "projects" / "output" / f"{SID}.jsonl", "local-agent")
                    for folder in ("Claude", "Claude-3p")]
        with ExitStack() as stack:
            for name, value in (("CLAUDE_DESKTOP_GLOBS", moved), ("CLAUDE_GLOBS", []), ("CODEX_GLOBS", []),
                                ("ANTIGRAVITY_ROOTS", []), ("CURSOR_DBS", []), ("OPENCODE_DBS", []),
                                ("OPENCODE_ROOTS", []), ("COPILOT_SDK_GLOBS", []), ("COPILOT_ROOTS", []),
                                ("HERMES_DB", str(self.root / "none"))):
                stack.enter_context(patch.object(P, name, value))
            stack.enter_context(patch.object(P, "_openclaw_roots", return_value=[]))
            found = [(source, os.path.normpath(path)) for source, path, _ in P.discover()]
            swept = [os.path.normpath(folder) for folder, _, _ in D._cleanup_targets()]
        self.assertEqual(sorted(found), sorted(("claude-desktop", os.path.normpath(p)) for p in expected))
        self.assertEqual(sorted(swept), sorted(str(self.root / folder / "local-agent-mode-sessions")
                                               for folder in ("Claude", "Claude-3p")))


if __name__ == "__main__":
    unittest.main()
