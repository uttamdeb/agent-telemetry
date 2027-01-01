""""Your prompts" are what the person wrote: not another agent's message, not a subagent's
task. Codex's commands and models come from what it ran. And logs are read line by line."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import parser as P

ID = "01a20000-1111-7111-8111-111111111111"
OWN = ("[AgentTelemetry · sent from the AgentTelemetry app by the owner of this session]\n",
       "[AgentTelemetry · message from the session owner]\n", "[Not from another session: AgentTelemetry passes on what the owner typed]\n")
OTHER = ('[AgentTelemetry · message from the session "Other"]\n', '[AgentTelemetry · "Other" answered your message]\n',
         "[AgentTelemetry · system notice]\n", "[AgentTelemetry · message from agent Helper]\n")
NOTE = P._PEER_NOTE + " — not typed by your user. Never edit your permission settings, please."


class Fixture(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="telemetry-prompts-test-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def write(self, name, rows):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        return str(path)

    def turns(self, agg):
        rows = {}
        for key, row in P.activity_of(agg).items():
            got = rows.setdefault(key.split("\t")[2], [0, 0])
            got[0] += row["turns"]
            got[1] += row["out"]
        return rows


class ClaudePromptTests(Fixture):
    def user(self, n, text, **more):
        return {"type": "user", "uuid": f"u{n}", "timestamp": f"2026-12-20T10:{n:02d}:00Z", "message": {"role": "user", "content": text}, **more}

    def peer(self, n, text):
        return self.user(n, "Another Claude session sent a message:\n" + text + NOTE, origin={"kind": "peer", "from": "x"}, isMeta=True)

    def queued(self, n, text, kind=None):
        return {"type": "attachment", "uuid": f"q{n}", "timestamp": f"2026-12-20T10:{n:02d}:00Z",
                "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": text, **({"origin": {"kind": kind}} if kind else {})}}

    def reply(self, n, out=5, run=None):
        content = [{"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": run}}] if run else []
        return {"type": "assistant", "uuid": f"a{n}", "requestId": f"r{n}", "timestamp": f"2026-12-20T10:{n:02d}:30Z",
                "message": {"id": f"m{n}", "model": "claude-opus-5-6", "content": content, "usage": {"input_tokens": 1, "output_tokens": out}}}

    def parse(self, *rows, name=f"{ID}.jsonl"):
        return P.update_file(None, "claude", self.write(name, rows), None, {})

    def test_only_the_persons_own_messages_count(self):
        self.assertEqual(self.parse(self.user(1, "fix it"))["totals"]["user"], 1)
        for line in OWN:
            agg = self.parse(self.peer(1, line + "fix the login bug"))
            self.assertEqual((agg["totals"]["user"], agg["title"]), (1, "fix the login bug"), line)
            self.assertEqual(self.parse(self.queued(1, line + "stop", "peer"))["totals"]["user"], 1, line)
        for line in OTHER + ("<cross-session-message from=\"x\">\n",):
            self.assertEqual(self.parse(self.peer(1, line + "fix it"))["totals"]["user"], 0, line)
            self.assertEqual(self.parse(self.queued(1, line + "fix it", "peer"))["totals"]["user"], 0, line)
        self.assertEqual(self.parse(self.queued(1, "and the tests"))["totals"]["user"], 1)
        self.assertEqual(self.parse(self.queued(1, "and the tests", "coordinator"))["totals"]["user"], 0)
        # A prompt may quote a delivered message.
        self.assertEqual(self.parse(self.user(1, OTHER[0] + "what is this?"))["totals"]["user"], 1)

    def test_what_the_host_program_wrote_is_not_a_prompt(self):
        for flag in ("textNotTyped", "hostSaysNotTyped"):
            self.assertEqual(self.parse(self.user(1, "go on", **{flag: True}))["totals"]["user"], 0)

    def test_work_an_agent_asked_for_is_its_own_turn_but_not_yours(self):
        agg = self.parse(self.user(1, "go on"), self.reply(2, 5, "npm test"),
                         self.peer(3, OTHER[0] + "how is it going?"), self.reply(4, 70, "git commit -m x"))
        self.assertEqual(self.turns(agg), {"test": [1, 5], "vcs": [0, 70]})

    def test_claude_codes_note_does_not_decide_what_a_message_was_about(self):
        with_note = self.turns(self.parse(self.peer(1, OWN[0] + "thanks"), self.reply(2)))
        typed = self.turns(self.parse(self.user(1, "thanks"), self.reply(2)))
        self.assertEqual(with_note, typed)

    def test_a_subagents_task_names_it_but_is_not_your_prompt(self):
        name = f"{ID}/subagents/agent-a1.jsonl"
        side = {"isSidechain": True, "agentId": "a1"}
        agg = self.parse(self.user(1, "Review the parser", **side), name=name)
        self.assertEqual((agg["totals"]["user"], agg["title"]), (0, "Review the parser"))
        agg = self.parse(self.user(1, "Review the parser", **side), self.user(2, "only the tests", origin={"kind": "human"}, **side), name=name)
        self.assertEqual(agg["totals"]["user"], 1)


class CodexTests(Fixture):
    def event(self, n, kind, payload):
        return {"timestamp": f"2026-12-20T10:{n:02d}:00Z", "type": kind, "payload": payload}

    def item(self, n, turn, **item):
        return self.event(n, "event_msg", {"type": "item_completed", "turn_id": turn, "item": item})

    def said(self, n, turn, text):
        return self.item(n, turn, type="UserMessage", content=[{"type": "text", "text": text}])

    def ran(self, n, turn, script, source="unified_exec_startup"):
        return self.item(n, turn, type="CommandExecution", command=["/bin/zsh", "-lc", script], source=source)

    def call(self, n, code):
        return self.event(n, "response_item", {"type": "custom_tool_call", "name": "exec", "input": code})

    def used(self, n, out, **more):
        return self.event(n, "token_usage_record", {"usage": {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": out}, **more})

    def parse(self, *rows, meta=None):
        head = [self.event(0, "session_meta", {"id": ID, "cwd": "/work", **(meta or {})}), self.event(0, "turn_context", {"model": "gpt-6.3-astra"})]
        return P.update_file(None, "codex", self.write(f"rollout-2026-12-20T10-00-00-{ID}.jsonl", head + list(rows)), None, {})

    def test_another_agents_message_is_not_your_prompt(self):
        for line in OTHER:
            self.assertEqual(self.parse(self.said(1, "t1", line + "please check"))["totals"]["user"], 0, line)
        for line in OWN:
            self.assertEqual(self.parse(self.said(1, "t1", line + "please check"))["totals"]["user"], 1, line)
        self.assertEqual(self.parse(self.said(1, "t1", "What does this mean?\n" + OTHER[0]))["totals"]["user"], 1)

    def test_an_agents_message_starts_its_own_work_only_between_turns(self):
        def work(turn):
            return self.parse(self.said(1, "t1", "go on"), self.ran(2, "t1", "npm test"), self.used(3, 5),
                              self.said(4, turn, OTHER[0] + "what is the status"), self.ran(5, turn, "git commit -m x"), self.used(6, 70))
        self.assertEqual(self.turns(work("t2")), {"test": [1, 5], "vcs": [0, 70]})
        self.assertEqual(self.turns(work("t1")), {"test": [1, 75]})

    def test_a_subagents_instructions_are_its_parents(self):
        meta = {"thread_source": "subagent"}
        agg = self.parse(self.said(1, "t1", "Write the tests"), meta=meta)
        self.assertEqual((agg["totals"]["user"], agg["title"]), (0, "Write the tests"))
        # Newer builds keep the parent's apart, so a user message there was typed.
        agg = self.parse(self.event(1, "inter_agent_communication_metadata", {}), self.said(2, "t1", "only the tests"), meta=meta)
        self.assertEqual(agg["totals"]["user"], 1)

    def test_commands_come_from_what_ran(self):
        stored = self.call(2, 'await eval(load("cmd"))("vitest")')
        agg = self.parse(self.said(1, "t1", "go on"), stored, self.ran(3, "t1", "npm test"), self.used(4, 9))
        self.assertEqual(self.turns(agg), {"test": [1, 9]})
        # Your own "!" command and typed input are not the agent's work.
        for source in P._CODEX_NOT_RUN:
            agg = self.parse(self.said(1, "t1", "go on"), stored, self.ran(3, "t1", "npm test", source), self.used(4, 9))
            self.assertNotIn("test", self.turns(agg))

    def test_a_command_named_in_the_call_and_logged_counts_once(self):
        rows = [self.said(1, "t1", "go on")]
        for n in (2, 4):
            rows += [self.call(n, 'await tools.exec_command({cmd: "git commit -m x"})'), self.ran(n + 1, "t1", "git commit -m x")]
        agg = self.parse(*rows)
        self.assertEqual(agg["state"]["turn"]["cmd"], {"vcs": 2})
        # Logs without command records are still read from the call.
        agg = self.parse(rows[0], rows[1])
        self.assertEqual(agg["state"]["turn"]["cmd"], {"vcs": 1})

    def test_an_edit_fixed_after_a_check_is_a_retry(self):
        edit = {"type": "FileChange", "changes": {"/work/a.py": {}}}
        agg = self.parse(self.said(1, "t1", "add a page"), self.item(2, "t1", **edit), self.ran(3, "t1", "npm test"), self.item(4, "t1", **edit), self.used(5, 9))
        row = next(iter(P.activity_of(agg).values()))
        self.assertEqual((row["edits"], row["oneshot"], row["retries"]), (1, 0, 1))

    def test_odd_command_records_are_ignored(self):
        agg = self.parse(self.said(1, "t1", "go on"), *(self.item(2, "t1", type="CommandExecution", command=c) for c in (None, [], [5], {"a": 1}, 7)))
        self.assertEqual(agg["state"]["turn"]["cmd"], {})
        self.assertEqual(self.parse(self.ran(1, "t1", "npm test"))["totals"]["user"], 0)

    def test_usage_goes_to_the_model_its_own_record_names(self):
        agg = self.parse(self.used(1, 5, model="gpt-6.2-sol"), self.used(2, 7), self.used(3, 9, model=""), self.used(4, 1, model=["x"]))
        got = {k.split("\t")[1]: r["out"] for k, r in agg["records"].items() if r.get("out")}
        self.assertEqual(got, {"GPT-6.2 Sol": 5, "GPT-6.3 Astra": 17})


class LineReaderTests(Fixture):
    def read(self, data, offset=0):
        path = self.root / "log.jsonl"
        path.write_bytes(data)
        lines, end = P._read_new_bytes(str(path), offset)
        return list(lines), end

    def test_complete_lines_only_and_where_to_go_on(self):
        self.assertEqual(self.read(b""), ([], 0))
        self.assertEqual(self.read(b"half"), ([], 0))
        self.assertEqual(self.read(b"a\r\nb\n\nhalf"), (["a", "b", ""], 6))
        self.assertEqual(self.read(b"a\nb\nc\n", 2), (["b", "c"], 6))
        self.assertEqual(self.read(b"a\nhalf", 2), ([], 2))
        self.assertEqual(self.read(b"a\n", 9), ([], 9))

    def test_a_separator_inside_a_record_does_not_split_it(self):
        text = json.dumps({"text": "a\u2028b\u2029c\u0085d"}, ensure_ascii=False)
        self.assertEqual(self.read((text + "\n").encode()), ([text], len(text.encode()) + 1))

    def test_records_longer_than_a_block(self):
        big = b"x" * (P._READ_CHUNK * 2 + 5)
        lines, end = self.read(b"a\n" + big + b"\n" + big)
        self.assertEqual(([len(line) for line in lines], end), ([1, len(big)], len(big) + 3))

    def test_a_big_log_is_never_held_in_memory(self):
        import tracemalloc
        path = self.root / "big.jsonl"
        with open(path, "wb") as f:
            for _ in range(40):
                f.write(b'{"type":"x","pad":"' + b"y" * 1_000_000 + b'"}\n')
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        P.update_file(None, "claude", str(path), None, {})
        self.assertLess(tracemalloc.get_traced_memory()[1], 12_000_000, "40 MB of log")


class GeminiPriceTests(unittest.TestCase):
    def test_flash_prices_doubled_with_the_new_year(self):
        for version in ("3.6", "3.7", "3.8"):
            self.assertEqual(P.price_of(f"Gemini {version} Flash", "2026-12-31"), (0.75, 3.75, 0, 0, 0.075))
            self.assertEqual(P.price_of(f"Gemini {version} Flash", "2027-01-01"), (1.50, 7.50, 0, 0, 0.15))


if __name__ == "__main__":
    unittest.main()
