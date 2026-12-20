"""Codex built-in tools (web search, image generation) are counted once per call,
whether a build logged them as response items, as completed items, or as both."""
import json
import tempfile
import unittest
from pathlib import Path

import parser as P

SESSION = "01a26a15-6ad1-7d20-b52e-ae2f6d4b81a8"


def line(kind, payload, ts):
    return json.dumps({"timestamp": ts, "type": kind, "payload": payload}, separators=(",", ":")) + "\n"


def started(turn, ts):
    return line("event_msg", {"type": "task_started", "turn_id": turn}, ts)


def item(turn, body, ts):
    return line("event_msg", {"type": "item_completed", "turn_id": turn, "item": body}, ts)


def rollout():
    return [
        line("session_meta", {"id": SESSION, "cwd": "/work/site"}, "2026-12-12T08:00:00Z"),
        line("turn_context", {"turn_id": "t1", "model": "gpt-6.1-terra"}, "2026-12-12T08:00:01Z"),
        # Builds up to 2026-07: each search logged twice, response item first.
        started("t1", "2026-12-12T08:00:02Z"),
        line("response_item", {"type": "web_search_call", "id": "ws_a"}, "2026-12-12T08:00:03Z"),
        item("t1", {"type": "WebSearch", "id": "ws_a", "query": "q"}, "2026-12-12T08:00:04Z"),
        item("t1", {"type": "WebSearch", "id": "other-id", "query": "q2"}, "2026-12-12T08:00:05Z"),
        line("response_item", {"type": "web_search_call", "id": "ws_b"}, "2026-12-12T08:00:06Z"),
        # Builds from 2026-08: Extension items only.
        started("t2", "2026-12-12T08:01:00Z"),
        item("t2", {"type": "Extension", "kind": "web.search", "id": "e1",
                    "action": {"type": "search"}}, "2026-12-12T08:01:01Z"),
        item("t2", {"type": "Extension", "kind": "web.search", "id": "e2",
                    "action": {"type": "openPage"}}, "2026-12-12T08:01:02Z"),
        item("t2", {"type": "Extension", "kind": "image_gen.generation", "id": "e3"},
             "2026-12-12T08:01:03Z"),
        # clock.sleep is also a function call: counted there, not again here.
        line("response_item", {"type": "function_call", "namespace": "clock", "name": "sleep"},
             "2026-12-12T08:01:04Z"),
        item("t2", {"type": "Extension", "kind": "clock.sleep", "id": "e4"}, "2026-12-12T08:01:05Z"),
        # Builds between: WebSearch items with no response item.
        started("t3", "2026-12-12T08:02:00Z"),
        item("t3", {"type": "WebSearch", "id": "w3", "query": "q3"}, "2026-12-12T08:02:01Z"),
    ]


class CodexBuiltinToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / f"rollout-2026-12-12T08-00-00-{SESSION}.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def parse(self, lines, agg=None):
        self.path.write_text("".join(lines), encoding="utf-8")
        return P.update_file(agg, "codex", str(self.path), None, {})

    def tools(self, agg):
        return {k.split("\t", 1)[1]: v for k, v in agg["tools"].items()}

    def test_each_call_counts_once_in_every_format(self):
        agg = self.parse(rollout())
        tools = self.tools(agg)
        self.assertEqual(tools.get("web_search"), 5)        # 2 twinned + 2 extension + 1 item
        self.assertEqual(tools.get("image_generation"), 1)
        self.assertEqual(tools.get("sleep"), 1)
        self.assertEqual(sum(r["tools"] for r in agg["records"].values()), 7)

    def test_appending_keeps_the_pairing(self):
        lines = rollout()
        agg = self.parse(lines[:4])                          # the response item only
        agg = self.parse(lines, agg)                         # then its twin and the rest
        self.assertEqual(self.tools(agg).get("web_search"), 5)

    def test_an_entry_parsed_before_this_rule_is_read_again(self):
        agg = self.parse(rollout())
        agg.pop("codex_tools_version")
        for k in [k for k in agg["tools"] if k.endswith("\tweb_search")]:
            agg["tools"][k] = 2                              # what the old parser counted
        self.assertTrue(P._codex_stale(agg))
        again = self.parse(rollout(), agg)
        self.assertEqual(self.tools(again).get("web_search"), 5)
        self.assertEqual(again["codex_tools_version"], P._CODEX_TOOLS_VERSION)


if __name__ == "__main__":
    unittest.main()
