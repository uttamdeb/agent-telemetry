"""Usage Claude Code bills but doesn't log, estimated from its cost-state totals.

Each scenario repeats what the real Claude Code (2.1.358) wrote against a pretend API
that knew exactly what it had billed. See docs/dev/field-conventions.md."""
from contextlib import ExitStack
import copy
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

OPUS, HAIKU = "claude-opus-5-6", "claude-haiku-5-5"
START = 1798301564414


def sid(n):
    return f"{n:08d}-1111-4111-8111-111111111111"


class Log:
    """One transcript, written the way Claude Code writes it."""

    def __init__(self, root, n, child=None, project="-work"):
        folder = Path(root) / project
        self.path = folder / f"{sid(n)}.jsonl" if child is None else folder / sid(n) / "subagents" / f"agent-{child}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lines, self.sid, self.child = [], sid(n), child

    def add(self, **row):
        self.lines.append(row)
        return self

    def reply(self, n, at, usage, model=OPUS, **more):
        inp, out, cr, cc5, *rest = usage
        cc1 = rest[0] if rest else 0
        return self.add(type="assistant", uuid=f"{n:08d}-aaaa", requestId=f"r{n}", timestamp=at, sessionId=self.sid,
                        **({"isSidechain": True, "agentId": self.child} if self.child else {}),
                        message={"id": f"m{n}", "role": "assistant", "model": model, "content": [{"type": "text", "text": "ok"}],
                                 "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr,
                                           "cache_creation_input_tokens": cc5 + cc1,
                                           "cache_creation": {"ephemeral_5m_input_tokens": cc5, "ephemeral_1h_input_tokens": cc1}}}, **more)

    def compact(self, at, before=100):
        return self.add(type="system", subtype="compact_boundary", uuid=f"c-{at}", timestamp=at,
                        compactMetadata={"trigger": "auto", "preTokens": before, "postTokens": 5})

    def state(self, totals, start=START):
        usage = {}
        for model, (inp, out, cr, cc5, *rest) in totals.items():
            cc1, ws = (list(rest) + [0, 0])[:2]
            usage[model] = {"inputTokens": inp, "outputTokens": out, "cacheReadInputTokens": cr,
                            "cacheCreationInputTokens": cc5 + cc1, "cacheCreationEphemeral5mInputTokens": cc5,
                            "cacheCreationEphemeral1hInputTokens": cc1, "webSearchRequests": ws, "costUSD": 1.0}
        return self.add(type="cost-state", sessionId=self.sid, startTime=start, modelUsage=usage)

    def write(self, count=None):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in self.lines[:count]), encoding="utf-8")
        return str(self.path)

    def parse(self, agg=None, count=None):
        return P.update_file(agg, "claude", self.write(count), None, {})


def estimates(files):
    """{(session, date, model): [in, out, cr, cc5, cc1, ws]} of what was added."""
    return {(P._leaf(a["path"])[:8], *key.split("\t")): [row["est"][f] for f in P.UNLOGGED_FIELDS]
            for a in files for key, row in a["records"].items() if "est" in row}


class ClaudeUnloggedTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="telemetry-unlogged-test-")
        self.addCleanup(scratch.cleanup)
        self.root = scratch.name

    def log(self, n=1, **kw):
        return Log(self.root, n, **kw)

    def found(self, *logs):
        return estimates(D._with_unlogged([log.parse() for log in logs]))

    def test_a_log_that_matches_the_totals_adds_nothing(self):
        log = self.log().reply(1, "2026-12-01T10:00:00Z", (1001, 11, 50001, 301)).state({OPUS: (1001, 11, 50001, 301)})
        files = [log.parse()]
        self.assertIs(D._with_unlogged(files), files)

    def test_the_request_behind_a_compaction_is_added_to_the_token(self):
        log = (self.log().reply(1, "2026-12-01T10:00:00Z", (1005, 15, 50005, 305))
               .compact("2026-12-01T10:01:00Z").reply(3, "2026-12-01T10:02:00Z", (1007, 17, 50007, 307))
               .state({OPUS: (3018, 48, 150018, 918)}))
        self.assertEqual(self.found(log), {("00000001", "2026-12-01", "Claude Opus 5.6"): [1006, 16, 50006, 306, 0, 0]})

    def test_a_resumed_chat_adds_only_what_each_run_grew_by(self):
        log = (self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (15, 2, 0, 0)})
               .reply(2, "2026-12-03T10:00:00Z", (20, 1, 0, 0)).state({OPUS: (35, 3, 0, 0)})
               .reply(3, "2026-12-05T10:00:00Z", (30, 1, 0, 0)).state({OPUS: (72, 4, 0, 0), HAIKU: (900, 20, 0, 0)}))
        self.assertEqual(self.found(log), {
            ("00000001", "2026-12-01", "Claude Opus 5.6"): [5, 1, 0, 0, 0, 0],
            ("00000001", "2026-12-05", "Claude Opus 5.6"): [7, 0, 0, 0, 0, 0],
            ("00000001", "2026-12-05", "Claude Haiku 5.5"): [900, 20, 0, 0, 0, 0]})

    def test_reading_the_log_as_it_grows_gives_the_same_answer(self):
        log = (self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).compact("2026-12-01T11:00:00Z")
               .state({OPUS: (500, 9, 0, 0)}).reply(2, "2026-12-03T10:00:00Z", (20, 1, 0, 0))
               .compact("2026-12-03T11:00:00Z").state({OPUS: (900, 12, 7, 0)}))
        agg = None
        for count in range(1, len(log.lines) + 1):
            agg = log.parse(agg, count)
        self.assertEqual(agg["unlogged"], log.parse()["unlogged"])
        self.assertEqual(len(agg["unlogged"]["runs"]), 2)

    def test_repeated_and_older_totals_are_ignored(self):
        log = (self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (15, 2, 0, 0)})
               .reply(2, "2026-12-01T11:00:00Z", (20, 1, 0, 0)).state({OPUS: (15, 2, 0, 0)}).state({OPUS: (12, 1, 0, 0)})
               .state({OPUS: (38, 3, 0, 0)}))
        self.assertEqual(self.found(log), {("00000001", "2026-12-01", "Claude Opus 5.6"): [8, 1, 0, 0, 0, 0]})

    def test_a_run_that_never_wrote_its_totals_only_lowers_the_estimate(self):
        log = (self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (10, 1, 0, 0)})
               .reply(2, "2026-12-02T10:00:00Z", (500, 50, 0, 0))                    # crashed: no totals
               .reply(3, "2026-12-03T10:00:00Z", (20, 1, 0, 0)).state({OPUS: (40, 3, 0, 0)}))
        self.assertEqual(self.found(log), {})

    def test_a_fork_does_not_count_the_original_again(self):
        original = (self.log(4).reply(8, "2026-12-01T10:00:00Z", (1008, 18, 50008, 308)).compact("2026-12-01T10:01:00Z")
                    .reply(10, "2026-12-01T10:02:00Z", (1010, 20, 50010, 310)).state({OPUS: (3027, 57, 150027, 927)}))
        # Its copy starts after the compaction, yet its totals still hold reply 8 and the summary.
        fork = (self.log(5).compact("2026-12-01T10:01:00Z").reply(10, "2026-12-01T10:02:00Z", (1010, 20, 50010, 310))
                .reply(11, "2026-12-01T12:00:00Z", (1011, 21, 50011, 311)).state({OPUS: (4038, 78, 200038, 1238)})
                .reply(12, "2026-12-01T13:00:00Z", (5, 5, 0, 0)).state({OPUS: (4050, 84, 200038, 1238)}))
        for order in ((original, fork), (fork, original)):
            self.assertEqual(self.found(*order), {
                ("00000004", "2026-12-01", "Claude Opus 5.6"): [1009, 19, 50009, 309, 0, 0],
                ("00000005", "2026-12-01", "Claude Opus 5.6"): [7, 1, 0, 0, 0, 0]})    # its own later run still counts

    def test_a_fork_is_recognized_when_the_original_itself_adds_nothing(self):
        original = self.log(1).reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (10, 1, 0, 0)}) \
            .compact("2026-12-01T10:05:00Z").state({OPUS: (99, 9, 0, 0)})
        fork = self.log(2).reply(2, "2026-12-01T12:00:00Z", (5, 1, 0, 0)).state({OPUS: (104, 10, 0, 0)})
        self.assertEqual(self.found(original, fork), {("00000001", "2026-12-01", "Claude Opus 5.6"): [89, 8, 0, 0, 0, 0]})

    def test_what_subagents_logged_is_taken_off(self):
        main = (self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).reply(2, "2026-12-01T11:00:00Z", (10, 1, 0, 0))
                .state({OPUS: (400, 40, 0, 0)}).reply(3, "2026-12-05T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (460, 50, 0, 0)}))
        inside = self.log(child="a1").reply(20, "2026-12-01T10:30:00Z", (300, 30, 0, 0))
        after = self.log(child="a2").reply(21, "2026-12-05T10:01:00Z", (5, 5, 0, 0))      # finished after its parent's last record
        other = self.log(2, child="a3").reply(22, "2026-12-01T10:30:00Z", (70, 7, 0, 0))  # another chat's
        files = [log.parse() for log in (main, inside, after, other)]
        for child in files[1:]:
            child["subagent"] = True
        self.assertEqual(estimates(D._with_unlogged(files)), {
            ("00000001", "2026-12-01", "Claude Opus 5.6"): [80, 8, 0, 0, 0, 0],
            ("00000001", "2026-12-05", "Claude Opus 5.6"): [45, 4, 0, 0, 0, 0]})
        # Only part of the ledger asked about: subagents and forks are still looked up in all of it.
        self.assertEqual(estimates(D._with_unlogged(files[:1], files))[("00000001", "2026-12-01", "Claude Opus 5.6")][0], 80)

    def test_days_follow_the_compactions_and_add_up(self):
        log = (self.log().reply(1, "2026-12-01T10:00:00Z", (1, 1, 0, 0)).compact("2026-12-02T10:00:00Z", 300)
               .compact("2026-12-04T10:00:00Z", 100).reply(2, "2026-12-05T10:00:00Z", (1, 1, 0, 0)).state({OPUS: (1003, 9, 0, 0)}))
        got = self.found(log)
        self.assertEqual({k[1]: v[:2] for k, v in got.items()}, {"2026-12-02": [750, 5], "2026-12-04": [251, 2]})

    def test_write_tiers_and_web_searches_are_kept(self):
        log = (self.log().reply(1, "2026-12-01T10:00:00Z", (1, 1, 0, 0, 40)).state({OPUS: (1, 1, 0, 6, 90, 3)}))
        self.assertEqual(self.found(log), {("00000001", "2026-12-01", "Claude Opus 5.6"): [0, 0, 0, 6, 50, 3]})
        row = next(iter(D._with_unlogged([log.parse()])[0]["records"].values()))
        self.assertEqual((row["cc"], row["cc5"], row["cc1"], row["est"]["cc"]), (96, 6, 90, 56))

    def test_fast_replies_and_long_context_names_are_the_same_model(self):
        log = self.log().reply(1, "2026-12-01T10:00:00Z", (100, 10, 0, 0))
        log.lines[0]["message"]["usage"]["speed"] = "fast"
        log.state({OPUS + "[1m]": (100, 10, 0, 0), OPUS: (4, 0, 0, 0)})
        self.assertEqual(self.found(log), {("00000001", "2026-12-01", "Claude Opus 5.6"): [4, 0, 0, 0, 0, 0]})

    def test_usage_kept_from_a_shortened_log_is_not_estimated_too(self):
        agg = self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (510, 60, 0, 0)}).parse()
        agg["_retained"] = {"dims": {"records": {"2026-12-01\tClaude Opus 5.6": {"in": 450, "out": 70}}}}
        self.assertEqual(estimates(D._with_unlogged([agg])), {("00000001", "2026-12-01", "Claude Opus 5.6"): [50, 0, 0, 0, 0, 0]})
        sent = D._export_agg(agg)
        self.assertNotIn("_retained", sent)
        sent = json.loads(json.dumps(sent))
        self.assertEqual(estimates(D._with_unlogged([sent])), {("00000001", "2026-12-01", "Claude Opus 5.6"): [50, 0, 0, 0, 0, 0]})

    def test_malformed_values_from_another_device_are_dropped(self):
        good = self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (30, 1, 0, 0)}).parse()
        for change in (lambda u: u.update(runs="x"), lambda u: u["runs"].__setitem__(0, 7),
                       lambda u: u["runs"][0].update(gap=[1]), lambda u: u["runs"][0].update(days={"today": 1}),
                       lambda u: u["runs"][0].update(days={"2026-12-01": -4}),
                       lambda u: u["runs"][0]["gap"].update({"Claude Opus 5.6": [1, 2]}),
                       lambda u: u["runs"][0]["gap"].update({"Claude Opus 5.6": [-1, 0, 0, 0, 0, 0]}),
                       lambda u: u["runs"][0]["gap"].update({"Claude Opus 5.6": [True, 0, 0, 0, 0, "9"]})):
            agg = copy.deepcopy(good)
            change(agg["unlogged"])
            self.assertEqual(estimates(D._with_unlogged([agg])), {})
        agg = copy.deepcopy(good)
        agg["unlogged"]["runs"][0].update(after=5, end={}, before="never")
        self.assertEqual(len(estimates(D._with_unlogged([agg]))), 1)
        for change in ({"closed": None}, {"start": ["x"]}, {"start": None}):      # a fork can't be ruled out
            odd = copy.deepcopy(agg)
            odd["unlogged"].update(change)
            self.assertEqual(estimates(D._with_unlogged([odd])), {})
        agg["unlogged"] = None
        self.assertEqual(estimates(D._with_unlogged([agg])), {})

    def test_malformed_cost_state_records_are_ignored(self):
        log = (self.log().add(type="cost-state", modelUsage={OPUS: {"inputTokens": 9}}, startTime=START)      # nothing before it
               .reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).add(type="cost-state", modelUsage=[], startTime=START)
               .add(type="cost-state", modelUsage={OPUS: {"inputTokens": 99}}, startTime="now")
               .add(type="cost-state", modelUsage={OPUS: 5, HAIKU: {"inputTokens": True, "outputTokens": "8"}}, startTime=START))
        self.assertEqual(self.found(log), {})

    def payload(self, files, peers=()):
        with ExitStack() as stack:
            for mock in (patch.dict(D._state, {"files": {a["path"]: a for a in files}}),
                         patch.object(D, "_peer_items", return_value=list(peers)), patch.object(D, "_local_id", return_value="local"),
                         patch.object(D, "_devices_meta", return_value=[]), patch.object(D, "_mcp_servers", return_value=[]),
                         patch.object(D, "_codex_config", return_value={"effort": None}), patch.object(D, "_context_files", return_value=[]),
                         patch.object(D, "_installed", return_value=[]),
                         patch.object(D.SN, "availability", return_value=(False, "Fixture"))):
                stack.enter_context(mock)
            return D.build_payload()

    def test_the_payload_prices_it_and_says_which_part_is_recorded(self):
        log = (self.log().reply(1, "2026-12-01T10:00:00Z", (1_000_000, 0, 0, 0)).compact("2026-12-01T11:00:00Z")
               .state({OPUS: (3_000_000, 0, 0, 0), HAIKU: (1000, 20, 0, 0)}))
        agg = log.parse()
        before = copy.deepcopy(agg)
        got = self.payload([agg])
        self.assertEqual(agg, before, "The ledger is never changed")
        rows = {r["model"]: r for r in got["records"]}
        opus, haiku = rows["Claude Opus 5.6"], rows["Claude Haiku 5.5"]
        self.assertEqual((opus["in"], opus["exact"]["in"], opus["asst"]), (3_000_000, 1_000_000, 1))
        self.assertAlmostEqual(opus["cost"], 3 * opus["exact"]["cost"])
        self.assertGreater(opus["cost"], 0)
        self.assertEqual((haiku["in"], haiku["exact"]), (1000, None))
        self.assertTrue(all("est" not in r for r in got["records"]))
        session = got["sessions"][0]
        self.assertEqual((session["in"], session["asst"]), (3_001_000, 1))
        self.assertAlmostEqual(session["cost"], opus["cost"] + haiku["cost"])
        self.assertEqual(list(session["exact_model_days"]), ["Claude Opus 5.6"])
        self.assertEqual(session["exact_days"]["2026-12-01"][1], 1_000_000)
        self.assertEqual(sum(p["tokens"] for p in got["projects"]), 3_001_020)

    def test_a_paired_device_shows_the_same_figures(self):
        log = self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (500, 5, 0, 0)})
        agg = log.parse()
        sent = json.loads(json.dumps(D._export_agg(agg)))
        self.assertNotIn("unlogged", sent["state"])
        sent["_device"] = "peer"
        far = self.payload([], [("peer:peer:" + agg["path"], sent)])
        near = self.payload([agg])
        self.assertEqual([(r["model"], r["in"], r["cost"], r["exact"]) for r in far["records"]],
                         [(r["model"], r["in"], r["cost"], r["exact"]) for r in near["records"]])
        self.assertEqual(near["records"][0]["in"], 500)

    def test_a_log_without_totals_is_untouched(self):
        agg = self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).parse()
        self.assertNotIn("unlogged", agg)
        got = self.payload([agg])
        self.assertNotIn("exact", got["records"][0])
        self.assertNotIn("exact_days", got["sessions"][0])

    def test_an_older_ledger_keeps_everything_and_rereads_available_logs(self):
        log = self.log().reply(1, "2026-12-01T10:00:00Z", (10, 1, 0, 0)).state({OPUS: (500, 5, 0, 0)})
        live = log.parse()
        for key in ("unlogged", "claude_unlogged_version"):
            live.pop(key)
        gone = dict(copy.deepcopy(live), archived=True, path=live["path"].replace("00000001", "00000009"))
        ledger = os.path.join(self.root, "ledger.json")
        Path(ledger).write_text(json.dumps({"version": 66, "files": {live["path"]: live, gone["path"]: gone}}), encoding="utf-8")
        with patch.object(D, "CACHE_PATH", ledger), patch.dict(D._state, {"files": {}}), patch.dict(D._dirty, {"v": False}):
            D.load_cache()
            kept = D._state["files"]
            self.assertEqual(set(kept), {live["path"], gone["path"]})
            fresh = P.update_file(kept[live["path"]], "claude", live["path"], None, {})
            self.assertEqual(len(fresh["unlogged"]["runs"]), 1)
            self.assertEqual(fresh["records"], live["records"])
            self.assertEqual(kept[gone["path"]], gone)
        self.assertTrue(D._peer_cache_ok(66))


if __name__ == "__main__":
    unittest.main()
