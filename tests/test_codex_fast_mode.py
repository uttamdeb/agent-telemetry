"""Codex Fast service tier: its turns price on their own "(fast)" model rows."""
import json
import tempfile
import unittest
from pathlib import Path

import parser as P
import session_timeline as timeline

SESSION = "019f458b-2aa4-7ce2-a086-d5929bd53200"


def line(kind, payload, ts):
    return json.dumps({"timestamp": ts, "type": kind, "payload": payload}, separators=(",", ":")) + "\n"


def settings(tier, ts, thread=SESSION):
    return line("event_msg", {"type": "thread_settings_applied", "thread_id": thread,
                              "thread_settings": {"model": "gpt-6.1-terra", "service_tier": tier}}, ts)


def started(turn, ts):
    return line("event_msg", {"type": "task_started", "turn_id": turn}, ts)


def usage(turn, ts, inp=1000, cached=600, out=50):
    return line("token_usage_record", {"turn_id": turn, "response_id": "r-" + ts, "usage": {
        "input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out}}, ts)


def rollout():
    """The shape seen on 2026-12-09: /fast pressed while a standard turn was still
    running, that turn interrupted, then "continue" sent as a Fast turn."""
    return [
        line("session_meta", {"id": SESSION, "cwd": "/work/tenbench"}, "2026-12-09T08:09:40Z"),
        settings("default", "2026-12-09T08:09:41.672Z"),
        started("turn-1", "2026-12-09T08:09:41.707Z"),
        line("turn_context", {"turn_id": "turn-1", "model": "gpt-6.1-terra", "effort": "xhigh"},
             "2026-12-09T08:09:41.873Z"),
        usage("turn-1", "2026-12-09T08:10:00Z"),
        settings("priority", "2026-12-09T08:15:36.105Z"),
        usage("turn-1", "2026-12-09T08:15:37.000Z"),       # still the standard turn
        line("event_msg", {"type": "turn_aborted", "turn_id": "turn-1"}, "2026-12-09T08:15:37.848Z"),
        settings("priority", "2026-12-09T08:15:42.349Z"),
        started("turn-2", "2026-12-09T08:15:42.356Z"),
        line("turn_context", {"turn_id": "turn-2", "model": "gpt-6.1-terra", "effort": "xhigh"},
             "2026-12-09T08:15:42.384Z"),
        line("event_msg", {"type": "item_completed", "item": {"type": "UserMessage", "content": [
            {"type": "text", "text": "continue"}]}}, "2026-12-09T08:15:42.398Z"),
        usage("turn-2", "2026-12-09T08:16:00Z"),
        line("response_item", {"type": "custom_tool_call", "name": "exec"}, "2026-12-09T08:16:01Z"),
        usage("turn-2", "2026-12-09T08:17:00Z"),
        line("event_msg", {"type": "item_completed", "item": {"type": "AgentMessage", "content": []}},
             "2026-12-09T08:18:32Z"),
        settings("default", "2026-12-09T08:22:40.525Z"),
        started("turn-3", "2026-12-09T08:22:40.543Z"),
        usage("turn-3", "2026-12-09T08:23:00Z"),
    ]


class CodexFastModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / f"rollout-2026-12-09T08-09-40-{SESSION}.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def parse(self, lines):
        self.path.write_text("".join(lines), encoding="utf-8")
        return P.update_file(None, "codex", str(self.path), None, {})

    def rows(self, agg):
        return {k.split("\t", 1)[1]: v for k, v in agg["records"].items() if k.startswith("2026-12-09")}

    def test_fast_turn_gets_its_own_row_and_the_interrupted_turn_does_not(self):
        rows = self.rows(self.parse(rollout()))
        fast, std = rows["GPT-6.1 Terra (fast)"], rows["GPT-6.1 Terra"]
        self.assertEqual((fast["req"], fast["in"], fast["cr"], fast["out"]), (2, 800, 1200, 100))
        self.assertEqual((fast["asst"], fast["tools"]), (1, 1))
        # turn-1 (both records, one after /fast was pressed) and turn-3 stay standard
        self.assertEqual(std["req"], 3)
        self.assertEqual(rows["(user)"]["user"], 1)

    def test_fast_rows_price_at_the_fast_rate(self):
        self.assertEqual(P.price_of("GPT-6.1 Terra" + P.FAST_SUFFIX), (2, 10, 2.50, 0, 0.10))
        # The page's ratios: 2x Standard, except GPT-5.5 (2.5x) and GPT-5 Mini (1.8x).
        # Every row must name a model PRICING knows, or its standard row costs $0.
        odd = {"GPT-5.5": 2.5, "GPT-5 Mini": 1.8}
        for model, rate in P.FAST_PRICING.items():
            if model.startswith("GPT-"):
                base = P.price_of(model)
                self.assertGreater(base[0], 0, model)
                self.assertAlmostEqual(rate[0] / base[0], odd.get(model, 2), msg=model)
                self.assertAlmostEqual(rate[4] / base[4], odd.get(model, 2), msg=model)

    def test_effort_is_observed_on_the_row_that_carries_the_usage(self):
        days = self.parse(rollout())["reasoning_effort"]["days"]
        self.assertEqual(days["2026-12-09\tGPT-6.1 Terra (fast)"]["levels"], {"xhigh": 2})
        self.assertEqual(days["2026-12-09\tGPT-6.1 Terra"]["levels"], {"xhigh": 2})

    def test_token_count_fallback_follows_the_running_turn(self):
        lines = [line("session_meta", {"id": SESSION}, "2026-12-09T08:00:00Z"),
                 line("turn_context", {"model": "gpt-6.1-terra"}, "2026-12-09T08:00:01Z"),
                 settings("priority", "2026-12-09T08:00:02Z"),
                 started("t", "2026-12-09T08:00:03Z"),
                 line("event_msg", {"type": "token_count", "info": {
                     "last_token_usage": {"input_tokens": 100, "output_tokens": 10},
                     "total_token_usage": {"input_tokens": 100, "output_tokens": 10}}},
                      "2026-12-09T08:00:04Z")]
        self.assertEqual(self.rows(self.parse(lines))["GPT-6.1 Terra (fast)"]["req"], 1)

    def test_another_threads_settings_and_unknown_tiers_stay_standard(self):
        lines = [line("session_meta", {"id": SESSION}, "2026-12-09T08:00:00Z"),
                 line("turn_context", {"model": "gpt-6.1-terra"}, "2026-12-09T08:00:01Z"),
                 settings("priority", "2026-12-09T08:00:02Z", thread="another-thread"),
                 started("a", "2026-12-09T08:00:03Z"),
                 usage("a", "2026-12-09T08:00:04Z"),
                 settings("flex", "2026-12-09T08:00:05Z"),
                 started("b", "2026-12-09T08:00:06Z"),
                 usage("b", "2026-12-09T08:00:07Z")]
        rows = self.rows(self.parse(lines))
        self.assertNotIn("GPT-6.1 Terra (fast)", rows)
        self.assertEqual(rows["GPT-6.1 Terra"]["req"], 2)

    def test_entries_parsed_before_the_tier_marker_reparse_in_full(self):
        agg = self.parse(rollout())
        self.assertEqual(agg["codex_tier_version"], P._CODEX_TIER_VERSION)
        self.assertFalse(P._codex_stale(agg))
        old = dict(agg)
        old.pop("codex_tier_version")
        self.assertTrue(P._codex_stale(old))
        # an old entry whose rows predate the split is read again, not appended to
        old["records"] = {"2026-12-09\tGPT-6.1 Terra": dict(agg["records"]["2026-12-09\tGPT-6.1 Terra"], req=99)}
        again = P.update_file(old, "codex", str(self.path), None, {})
        self.assertEqual(self.rows(again)["GPT-6.1 Terra (fast)"]["req"], 2)
        self.assertEqual(self.rows(again)["GPT-6.1 Terra"]["req"], 3)

    def test_timeline_requests_and_turn_start_name_fast_mode(self):
        self.path.write_text("".join(rollout()), encoding="utf-8")
        events = timeline.timeline("codex", self.path, SESSION)["events"]
        requests = [e.get("model") for e in events if e.get("kind") == "request"]
        self.assertEqual(requests, ["GPT-6.1 Terra", "GPT-6.1 Terra", "GPT-6.1 Terra (fast)",
                                    "GPT-6.1 Terra (fast)", "GPT-6.1 Terra"])
        starts = [e.get("label") for e in events if e.get("kind") == "session"
                  and str(e.get("label", "")).startswith("Turn started")]
        self.assertEqual(starts, ["Turn started", "Turn started · fast mode", "Turn started"])


if __name__ == "__main__":
    unittest.main()
