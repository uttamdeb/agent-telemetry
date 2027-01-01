"""The requests behind Claude Code's compactions, which it records outside the transcript in
<session>/subagents/model-calls/calls.jsonl.record. See docs/dev/field-conventions.md."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_claude_unlogged import HAIKU, OPUS, Log, estimates, sid
import dashboard as D
import parser as P

ROW = "2026-12-20\tClaude Opus 5.6"


class Calls:
    """One session's call file, written the way Claude Code 2.1.358 writes it."""

    def __init__(self, root, n=1):
        self.path = Path(root) / "-work" / sid(n) / "subagents" / "model-calls" / "calls.jsonl.record"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lines = []

    def add(self, n, at, usage, agent=None, model=OPUS, source="compact", answered=True, **extra):
        runs = [{"agentId": "model-calls"}, {"agentId": agent} if agent else {}]
        inp, out, cr, cc5 = usage
        base = {"isSidechain": True, "agentId": "model-calls", "timestamp": at}
        came = {"requestId": f"call{n}", "isAborted": not answered}
        if answered:
            came["usage"] = {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr,
                             "cache_creation_input_tokens": cc5, "output_tokens_details": {"thinking_tokens": 0},
                             "cache_creation": {"ephemeral_5m_input_tokens": cc5, "ephemeral_1h_input_tokens": 0}, **extra}
        self.lines += [
            {**base, "type": "attachment", "uuid": f"s{n}", "parentUuid": None,
             "attachment": {"type": "model_call", "source": source, "sent": {"model": model, "from": {"runs": runs}}}},
            {**base, "type": "user", "uuid": f"u{n}", "parentUuid": f"s{n}", "isMeta": True, "message": {"role": "user", "content": "Summarize"}},
            {**base, "type": "attachment", "uuid": f"c{n}", "parentUuid": f"u{n}",
             "attachment": {"type": "model_call", "source": source, "came": came}}]
        return self

    def write(self, tail=""):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in self.lines) + tail, encoding="utf-8")
        return self


class ClaudeModelCallTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="telemetry-calls-test-")
        self.addCleanup(scratch.cleanup)
        self.root = scratch.name

    def log(self, **kw):
        return Log(self.root, 1, **kw).reply(1, "2026-12-20T10:00:00Z", (10, 1, 100, 5))

    def usage(self, agg, row=ROW):
        return [agg["records"].get(row, {}).get(f, 0) for f in ("in", "out", "cr", "cc5", "asst")]

    def test_a_compaction_is_counted_on_its_day_and_adds_no_reply(self):
        Calls(self.root).add(1, "2026-12-20T11:00:00Z", (2, 300, 400_000, 50)).write()
        agg = self.log().parse()
        self.assertEqual(self.usage(agg), [12, 301, 400_100, 55, 1])
        self.assertEqual([agg["totals"][f] for f in ("in", "out", "cr", "cc", "asst")], [12, 301, 400_100, 55, 1])
        self.assertEqual(agg["ctx"]["2026-12-20\t400k+"]["n"], 1)
        self.assertEqual(sum(row["turns"] for row in P.activity_of(agg).values()), 0)

    def test_each_transcript_takes_only_its_own_calls(self):
        (Calls(self.root).add(1, "2026-12-20T11:00:00Z", (1, 0, 0, 0)).add(2, "2026-12-20T11:00:00Z", (20, 0, 0, 0), agent="a1")
         .add(3, "2026-12-20T11:00:00Z", (300, 0, 0, 0), agent="w1")).write()
        self.assertEqual(self.usage(self.log().parse())[0], 11)
        self.assertEqual(self.usage(self.log(child="a1").parse())[0], 30)
        flow = self.log(child="w1")
        flow.path = flow.path.parent / "workflows" / "wf_1" / flow.path.name
        flow.path.parent.mkdir(parents=True)
        self.assertEqual(self.usage(flow.parse())[0], 310)
        self.assertEqual(self.usage(self.log(child="other").parse())[0], 10)

    def test_a_call_recorded_later_is_added_though_the_transcript_is_unchanged(self):
        calls, log = Calls(self.root).add(1, "2026-12-20T11:00:00Z", (1, 0, 0, 0)).write(), self.log()
        path = log.write()
        agg = P.update_file(None, "claude", path, None, {})
        mark = D._parse_mark(agg)
        self.assertEqual(D._parse_mark(P.update_file(agg, "claude", path, None, {})), mark)
        calls.add(2, "2026-12-21T11:00:00Z", (7, 0, 0, 0)).write()
        agg = P.update_file(agg, "claude", path, None, {})
        self.assertEqual((self.usage(agg)[0], self.usage(agg, "2026-12-21\tClaude Opus 5.6")[0]), (11, 7))
        self.assertNotEqual(D._parse_mark(agg), mark, "A new call has to be saved and sent to other devices")

    def test_calls_are_kept_when_the_log_is_read_again_without_their_file(self):
        calls, log = Calls(self.root).add(1, "2026-12-20T11:00:00Z", (1, 0, 0, 0)).write(), self.log()
        agg = log.parse()
        calls.path.unlink()
        agg["claude_unlogged_version"] = 1
        again = P.update_file(agg, "claude", str(log.path), None, {})
        self.assertEqual(self.usage(again), [11, 1, 100, 5, 1])

    def test_repeated_unanswered_unfinished_and_odd_records(self):
        calls = (Calls(self.root).add(1, "2026-12-20T11:00:00Z", (1, 0, 0, 0)).add(1, "2026-12-20T11:00:01Z", (1, 0, 0, 0))
                 .add(2, "2026-12-20T11:00:00Z", (50, 0, 0, 0), answered=False)
                 .add(3, "2026-12-20T11:00:00Z", (60, 0, 0, 0), source="something-new")
                 .add(4, "no time", (70, 0, 0, 0)).add(5, "2026-12-20T11:00:00Z", (-80, 0, 0, 0)))
        calls.lines += [[1], "text", {"attachment": "x"}, {"attachment": {"source": "compact", "sent": "x", "came": {"usage": {"input_tokens": 9}}}}]
        calls.write(tail='{"attachment": {"source": "comp')
        with patch.object(sys, "stderr") as err:
            self.assertEqual(self.usage(self.log().parse())[0], 11)
        self.assertIn("not understood", "".join(c.args[0] for c in err.write.call_args_list))

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs file permissions")
    def test_an_unreadable_call_file_does_not_stop_the_transcript(self):
        calls = Calls(self.root).add(1, "2026-12-20T11:00:00Z", (1, 0, 0, 0)).write()
        calls.path.chmod(0)
        self.addCleanup(calls.path.chmod, 0o600)
        with patch.object(sys, "stderr") as err:
            self.assertEqual(self.usage(self.log().parse())[0], 10)
        self.assertTrue(err.write.called)

    def test_price_options_and_haikus_long_prompts_are_kept(self):
        (Calls(self.root).add(1, "2026-12-20T11:00:00Z", (5, 0, 0, 0), speed="fast")
         .add(2, "2026-12-20T11:00:00Z", (6, 0, 0, 0), inference_geo="us")
         .add(3, "2026-12-20T11:00:00Z", (7, 2, 150_000, 0), model=HAIKU).add(4, "2026-12-20T11:00:00Z", (8, 1, 50_000, 0), model=HAIKU)).write()
        agg = self.log().parse()
        self.assertEqual(self.usage(agg, ROW + P.FAST_SUFFIX)[0], 5)
        self.assertEqual(self.usage(agg, ROW + P.US_SUFFIX)[0], 6)
        haiku = agg["records"]["2026-12-20\tClaude Haiku 5.5"]
        self.assertEqual((haiku["in"], haiku["lc_in"], haiku["lc_cr"]), (15, 7, 150_000))

    def test_recorded_calls_are_taken_off_the_estimate_of_their_own_run(self):
        log = (Log(self.root, 1).reply(1, "2026-12-20T10:00:00Z", (10, 1, 0, 0)).compact("2026-12-20T11:00:00Z").state({OPUS: (40, 9, 500, 0)})
               .reply(2, "2026-12-22T10:00:00Z", (10, 1, 0, 0)).compact("2026-12-22T11:00:00Z").state({OPUS: (75, 19, 900, 0)}))
        Calls(self.root).add(1, "2026-12-20T10:59:00Z", (30, 8, 500, 0)).add(2, "2026-12-22T10:59:00Z", (20, 9, 400, 0)).write()
        agg = log.parse()
        before = copy.deepcopy(agg)
        wanted = {("00000001", "2026-12-22", "Claude Opus 5.6"): [5, 0, 0, 0, 0, 0]}
        self.assertEqual(estimates(D._with_unlogged([agg])), wanted)
        self.assertEqual(agg, before, "The ledger is never changed")
        total = D._with_unlogged([agg])[0]["records"]
        self.assertEqual(sum(row["in"] for row in total.values()), 75, "Exactly what Claude Code says it used")
        # Another device gets the result, not the calls, and a copy that claims some is ignored.
        sent = json.loads(json.dumps(D._export_agg(agg)))
        self.assertNotIn("model_calls", sent)
        self.assertEqual(estimates(D._with_unlogged([sent])), wanted)
        sent["model_calls"] = {"x": "odd"}
        with patch.object(D, "_peer_cfg", return_value={"peers": {"p": {}}}), patch.dict(D._peer, {"mirrors": {}}):
            D._set_mirror("p", {"cache_version": D.CACHE_VERSION, "files": {"f": sent}})
            self.assertEqual(estimates(D._with_unlogged([D._peer["mirrors"]["p"]["f"]])), wanted)

    def test_a_subagents_calls_are_taken_off_its_parents_estimate(self):
        Calls(self.root).add(1, "2026-12-20T10:30:00Z", (30, 0, 0, 0), agent="a1").write()
        child = Log(self.root, 1, child="a1").reply(5, "2026-12-20T10:00:00Z", (4, 0, 0, 0)).reply(6, "2026-12-20T10:40:00Z", (6, 0, 0, 0))
        main = Log(self.root, 1).reply(1, "2026-12-20T09:00:00Z", (10, 0, 0, 0)).reply(2, "2026-12-20T11:00:00Z", (10, 0, 0, 0)).state({OPUS: (60, 0, 0, 0)})
        files = [main.parse(), child.parse()]
        self.assertEqual(estimates(D._with_unlogged(files)), {})
        self.assertEqual(sum(a["totals"]["in"] for a in files), 60)

    def test_an_older_ledger_rereads_available_logs_and_keeps_the_rest(self):
        log = self.log()
        live = log.parse()
        live["claude_unlogged_version"] = 1
        live.pop("model_calls", None)
        gone = dict(copy.deepcopy(live), archived=True, path=live["path"].replace("00000001", "00000009"))
        Calls(self.root).add(1, "2026-12-20T11:00:00Z", (1, 0, 0, 0)).write()
        ledger = os.path.join(self.root, "ledger.json")
        Path(ledger).write_text(json.dumps({"version": 67, "files": {live["path"]: live, gone["path"]: gone}}), encoding="utf-8")
        with patch.object(D, "CACHE_PATH", ledger), patch.dict(D._state, {"files": {}}), patch.dict(D._dirty, {"v": False}):
            D.load_cache()
            kept = D._state["files"]
            fresh = P.update_file(kept[live["path"]], "claude", live["path"], None, {})
            self.assertEqual(self.usage(fresh)[0], 11)
            self.assertEqual(kept[gone["path"]], gone)
        self.assertTrue(D._peer_cache_ok(67))


if __name__ == "__main__":
    unittest.main()
