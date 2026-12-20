"""A computer restored from a backup of its export: shown as that computer, never
pulled, and never counted twice with this machine's own copy of a conversation."""
from pathlib import Path
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dashboard as D

OLD = "a" * 32
PAIRED = "b" * 32
U1 = "11111111-2222-4333-8444-555555555555"
U2 = "66666666-7777-4888-9999-aaaaaaaaaaaa"


def agg(path, source="claude"):
    return {"source": source, "path": path, "records": {"2026-12-01\tclaude-opus-5-5": {"in": 10, "out": 5}},
            "sessions": [], "totals": {}}


def export(device_id=OLD, version=None, files=None):
    return {"proto": D.PEER_PROTO, "cache_version": D.CACHE_VERSION if version is None else version,
            "device_id": device_id, "device": {"name": "Old MacBook", "os": "macOS 27.1"},
            "app": "v2.4.1", "files": files if files is not None else {
                f"/Users/old/.claude/projects/p/{U1}.jsonl": agg(f"/Users/old/.claude/projects/p/{U1}.jsonl"),
                f"/Users/old/.claude/projects/p/{U2}.jsonl": agg(f"/Users/old/.claude/projects/p/{U2}.jsonl"),
                "not a dict": "x"}}


class RestoredDeviceTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="restored-")
        self.addCleanup(scratch.cleanup)
        self.dir = scratch.name
        for name, value in (("DATA_DIR", self.dir), ("PEERS_PATH", os.path.join(self.dir, ".peers.json")),
                            ("PEER_DIR", os.path.join(self.dir, ".peers"))):
            patcher = patch.object(D, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, values in ((D._peer, {"cfg": None, "mirrors": {}}),
                               (D._state, {"files": {f"/Users/me/.claude/projects/q/{U1}.jsonl":
                                                     agg(f"/Users/me/.claude/projects/q/{U1}.jsonl")}})):
            patcher = patch.dict(target, values)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.local = D._local_id()

    def test_restore_shows_the_old_computer_and_keeps_a_private_copy(self):
        with patch.object(D, "notify_refresh") as refreshed:
            self.assertEqual(D.import_restored_copy(export(), restored_at=1_800_000_000), OLD)
        refreshed.assert_called_once()
        peer = D._peer_cfg()["peers"][OLD]
        self.assertEqual((peer["name"], peer["os"], peer["restored"]), ("Old MacBook", "macOS 27.1", 1_800_000_000))
        self.assertNotIn("addr", peer)
        mirror = Path(D.PEER_DIR) / f"{OLD}.json"
        if os.name != "nt":   # Windows has no POSIX permission bits
            self.assertEqual(stat.S_IMODE(mirror.stat().st_mode), 0o600)
        self.assertNotIn("not a dict", json.loads(mirror.read_text())["files"])
        status = {p["id"]: p for p in D.devices_status()["peers"]}
        self.assertEqual(status[OLD]["restored"], 1_800_000_000)
        meta = {d["id"]: d for d in D._devices_meta()}
        self.assertEqual(meta[OLD]["restored"], 1_800_000_000)
        # the saved config reloads it as restored
        D._peer["cfg"], D._peer["mirrors"] = None, {}
        D._load_mirrors()
        self.assertIn(OLD, D._peer["mirrors"])

    def test_this_computers_copy_of_a_conversation_wins_over_a_restored_one(self):
        D.import_restored_copy(export())
        keys = [k for k, _ in D._peer_items()]
        self.assertEqual(keys, [f"peer:{OLD}:/Users/old/.claude/projects/p/{U2}.jsonl"])
        # a paired device's logs are its own: nothing is hidden
        with D._peer_lock:
            D._peer_cfg()["peers"][PAIRED] = {"name": "PC", "addr": "pc.local"}
        D._set_mirror(PAIRED, {"cache_version": D.CACHE_VERSION,
                               "files": {f"C:/Users/x/{U1}.jsonl": agg(f"C:/Users/x/{U1}.jsonl")}})
        self.assertIn(f"peer:{PAIRED}:C:/Users/x/{U1}.jsonl", [k for k, _ in D._peer_items()])

    def test_a_restored_computer_is_never_pulled(self):
        D.import_restored_copy(export())
        with patch.object(D, "_pull_any", side_effect=AssertionError("pulled")), patch.object(D, "_save_peer_cfg"):
            D._sync_peer(OLD)
        self.assertIsNone(D._peer_cfg()["peers"][OLD].get("error"))
        self.assertNotIn("last_try", D._peer_cfg()["peers"][OLD])

    def test_refusals(self):
        with self.assertRaisesRegex(ValueError, "from this computer"):
            D.import_restored_copy(export(device_id=self.local))
        with self.assertRaisesRegex(ValueError, "isn't an AgentTelemetry backup"):
            D.import_restored_copy({"proto": D.PEER_PROTO, "files": {}, "device_id": "nope"})
        with self.assertRaisesRegex(ValueError, "isn't an AgentTelemetry backup"):
            D.import_restored_copy(["not", "a", "dict"])
        with self.assertRaisesRegex(ValueError, "AgentTelemetry v9, which this version can't read"):
            D.import_restored_copy({**export(version=1), "app": "v9"})
        with D._peer_lock:
            D._peer_cfg()["peers"][PAIRED] = {"name": "Work PC", "addr": "pc.local"}
        with self.assertRaisesRegex(ValueError, "Work PC is connected in Your devices"):
            D.import_restored_copy(export(device_id=PAIRED))
        self.assertFalse((Path(D.PEER_DIR) / f"{PAIRED}.json").exists())

    def test_restoring_again_replaces_the_copy_and_remove_deletes_it(self):
        D.import_restored_copy(export(), restored_at=1)
        added = D._peer_cfg()["peers"][OLD]["added"]
        D.import_restored_copy(export(files={f"/x/{U2}.jsonl": agg(f"/x/{U2}.jsonl")}), restored_at=2)
        self.assertEqual(D._peer_cfg()["peers"][OLD]["restored"], 2)
        self.assertEqual(D._peer_cfg()["peers"][OLD]["added"], added)
        self.assertEqual(list(D._peer["mirrors"][OLD]), [f"/x/{U2}.jsonl"])
        D.devices_action({"action": "disconnect", "id": OLD})
        self.assertNotIn(OLD, D._peer_cfg()["peers"])
        self.assertFalse((Path(D.PEER_DIR) / f"{OLD}.json").exists())


if __name__ == "__main__":
    unittest.main()
