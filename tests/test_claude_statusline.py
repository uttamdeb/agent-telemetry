"""Connect Claude's status line: the confirmed settings edit, its undo, and the script it runs."""
import http.client
import json
import os
import runpy
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import accounts as A
import dashboard as D

PAYLOAD = {"rate_limits": {"five_hour": {"used_percentage": 75, "resets_at": 1797100000},
                           "seven_day": {"used_percentage": 11.5, "resets_at": 1797500000},
                           "spend_limit": {"used_percentage": 90, "secret": "DO NOT COPY"}},
           "session_id": "DO NOT COPY", "cwd": "/DO/NOT/COPY", "context_window": {"used_percentage": 40}}


class StatusLineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root / "app support" / "AgentTelemetryNative"
        self.claude = self.root / ".claude"; self.claude.mkdir()
        self.settings = self.claude / "settings.json"
        for item in (patch.object(A.N, "support_dir", return_value=self.app),
                     patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude)})):
            item.start(); self.addCleanup(item.stop)

    def write(self, value, indent=2):
        self.settings.write_text(json.dumps(value, indent=indent) + "\n", encoding="utf-8")

    def read(self):
        return json.loads(self.settings.read_text(encoding="utf-8"))

    def change(self, action):
        return A.change_statusline(action, A.statusline_status(detail=True)["signature"], True)

    def test_connect_sets_only_the_status_line_and_disconnect_removes_it(self):
        before = {"model": "opus", "env": {"KEEP": "1"}, "permissions": {"allow": ["Bash(ls)"]}, "theme": "dark"}
        self.write(before, indent=4)
        self.assertEqual(A.statusline_status(), {"state": "off", "error": None})
        plan = A.statusline_status(detail=True)
        self.assertIsNone(plan["previous_command"]); self.assertTrue(plan["folder_exists"])
        self.assertEqual(plan["settings_path"], str(self.claude.resolve() / "settings.json"))
        result = self.change("connect")
        self.assertEqual(result["state"], "connected")
        after = self.read()
        self.assertEqual(list(after), ["model", "env", "permissions", "theme", "statusLine"])
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertEqual(after["statusLine"], {"type": "command", "command": plan["command"]})
        self.assertIn('\n    "model"', self.settings.read_text(encoding="utf-8"))  # its own indentation
        self.assertEqual((self.app / A.STATUSLINE_SCRIPT).read_text(encoding="utf-8"), A.STATUSLINE_SOURCE)
        self.assertIsNone(json.loads((self.app / A.STATUSLINE_STATE).read_text())["previous"])
        (self.app / "claude-quota-snapshot.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.change("disconnect")["state"], "off")
        self.assertEqual(self.read(), before)
        for name in (A.STATUSLINE_SCRIPT, A.STATUSLINE_STATE, "claude-quota-snapshot.json"):
            self.assertFalse((self.app / name).exists(), name)

    def test_an_existing_status_line_keeps_showing_and_comes_back_exactly(self):
        mine = {"type": "command", "command": "~/.claude/statusline.sh", "padding": 2, "refreshInterval": 5}
        self.write({"statusLine": mine})
        self.assertEqual(A.statusline_status(detail=True)["previous_command"], "~/.claude/statusline.sh")
        self.change("connect")
        wrapped = self.read()["statusLine"]
        self.assertEqual({k: wrapped[k] for k in ("padding", "refreshInterval")}, {"padding": 2, "refreshInterval": 5})
        self.assertNotEqual(wrapped["command"], mine["command"])
        self.assertEqual(A.statusline_status(detail=True)["previous_command"], "~/.claude/statusline.sh")
        self.change("connect")  # connecting again keeps the original, not our own line
        self.assertEqual(json.loads((self.app / A.STATUSLINE_STATE).read_text())["previous"], mine)
        self.change("disconnect")
        self.assertEqual(self.read(), {"statusLine": mine})

    def test_a_missing_settings_file_is_created_and_left_empty_after(self):
        self.assertEqual(A.statusline_status(detail=True)["signature"], "absent")
        self.change("connect")
        self.assertEqual(list(self.read()), ["statusLine"])
        if os.name != "nt": self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        self.change("disconnect")
        self.assertEqual(self.read(), {})

    def test_refuses_without_consent_a_stale_view_or_a_broken_file(self):
        self.write({"model": "opus"})
        signature = A.statusline_status(detail=True)["signature"]
        with self.assertRaises(ValueError): A.change_statusline("connect", signature, "yes")
        with self.assertRaises(ValueError): A.change_statusline("install", signature, True)
        self.write({"model": "sonnet"})  # Claude Code changed it after the dialog opened
        with self.assertRaisesRegex(ValueError, "changed since"): A.change_statusline("connect", signature, True)
        self.assertEqual(self.read(), {"model": "sonnet"})
        self.settings.write_text('{"model": "opus", // a comment\n}', encoding="utf-8")
        status = A.statusline_status(detail=True)
        self.assertEqual(status["state"], "unreadable"); self.assertIn("valid JSON", status["error"])
        with self.assertRaisesRegex(ValueError, "valid JSON"): A.change_statusline("connect", status["signature"], True)
        self.assertEqual(self.settings.read_text(encoding="utf-8"), '{"model": "opus", // a comment\n}')
        self.settings.write_text("[]", encoding="utf-8")
        self.assertEqual(A.statusline_status()["state"], "unreadable")

    def test_a_status_line_someone_else_set_later_is_left_alone(self):
        self.write({})
        self.change("connect")
        theirs = {"type": "command", "command": "npx ccstatusline"}
        self.write({"statusLine": theirs})
        self.assertEqual(A.statusline_status()["state"], "off")
        with self.assertRaisesRegex(ValueError, "isn't AgentTelemetry's"): self.change("disconnect")
        self.assertEqual(self.read(), {"statusLine": theirs})

    def test_status_says_whether_the_last_reading_had_limits(self):
        self.write({})
        self.change("connect")
        self.assertNotIn("reading", A.statusline_status())
        A.capture_claude({"session_id": "api-key session"})
        self.assertEqual(A.statusline_status()["reading"]["limits"], 0)
        A.capture_claude(PAYLOAD)
        self.assertEqual(A.statusline_status()["reading"]["limits"], 2)
        (self.app / "claude-quota-snapshot.json").write_text("[broken", encoding="utf-8")
        self.assertNotIn("reading", A.statusline_status())

    def test_a_python_that_is_gone_asks_for_a_reconnect(self):
        self.write({})
        self.change("connect")
        state = json.loads((self.app / A.STATUSLINE_STATE).read_text())
        state["python"] = str(self.root / "gone" / "python3")
        (self.app / A.STATUSLINE_STATE).write_text(json.dumps(state), encoding="utf-8")
        status = A.statusline_status()
        self.assertEqual(status["state"], "broken"); self.assertIn("Reconnect", status["error"])
        self.change("connect")
        self.assertEqual(A.statusline_status()["state"], "connected")

    def test_an_app_update_refreshes_the_script_it_runs(self):
        self.write({})
        self.change("connect")
        (self.app / A.STATUSLINE_SCRIPT).write_text("# an older version\n", encoding="utf-8")
        A.statusline_status()
        self.assertEqual((self.app / A.STATUSLINE_SCRIPT).read_text(encoding="utf-8"), A.STATUSLINE_SOURCE)

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_a_symlinked_settings_file_stays_a_symlink(self):
        dotfiles = self.root / "dotfiles"; dotfiles.mkdir()
        (dotfiles / "claude.json").write_text('{\n  "model": "opus"\n}\n', encoding="utf-8")
        self.settings.symlink_to(dotfiles / "claude.json")
        self.change("connect")
        self.assertTrue(self.settings.is_symlink())
        self.assertIn("statusLine", json.loads((dotfiles / "claude.json").read_text(encoding="utf-8")))

    # ---- the script Claude Code runs ----
    def run_script(self, payload, previous=None, shell=None):
        self.app.mkdir(parents=True, exist_ok=True)
        script = A._write_script() if not (self.app / A.STATUSLINE_SCRIPT).exists() else self.app / A.STATUSLINE_SCRIPT
        (self.app / A.STATUSLINE_STATE).write_text(json.dumps({"previous": previous}), encoding="utf-8")
        command = shell or [sys.executable, str(script)]
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        return subprocess.run(command, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)

    def test_the_script_saves_only_the_two_windows_and_shows_them(self):
        done = self.run_script(PAYLOAD)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode("utf-8").strip(), "5-hour limit: 25% left · Weekly limit: 88.5% left")
        saved = (self.app / "claude-quota-snapshot.json").read_text(encoding="utf-8")
        self.assertNotIn("DO NOT COPY", saved); self.assertNotIn("context_window", saved)
        self.assertEqual(json.loads(saved)["rate_limits"], {"five_hour": {"used_percentage": 75, "resets_at": 1797100000},
                                                            "seven_day": {"used_percentage": 11.5, "resets_at": 1797500000}})
        claude = next(e for e in A.build_accounts([], "local")["entries"] if e["source"] == "claude")
        self.assertEqual(claude["snapshots"][0]["origin"], "Claude status-line capture")
        self.assertEqual([w["remaining_percent"] for w in claude["snapshots"][0]["windows"]], [25, 88.5])
        # Before Claude's first reply, or with an API key, there are no limits: a blank line.
        done = self.run_script({"session_id": "x"})
        self.assertEqual((done.returncode, done.stdout), (0, b""))
        self.assertEqual(json.loads((self.app / "claude-quota-snapshot.json").read_text())["rate_limits"], {})
        # Bad values are dropped, never stored as numbers.
        self.run_script({"rate_limits": {"five_hour": {"used_percentage": "75", "resets_at": True}}})
        self.assertEqual(json.loads((self.app / "claude-quota-snapshot.json").read_text())["rate_limits"],
                         {"five_hour": {"used_percentage": None, "resets_at": None}})
        # Not JSON: nothing saved, the status line still answers.
        done = self.run_script(b"not json")
        self.assertEqual(done.returncode, 0); self.assertIn(b"couldn't save Claude's limits", done.stderr)

    def test_the_script_runs_the_previous_status_line_with_the_same_input(self):
        done = self.run_script(PAYLOAD, {"type": "command", "command": "echo previous-line"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode().strip(), "previous-line")
        self.assertIn("five_hour", (self.app / "claude-quota-snapshot.json").read_text())
        if os.name != "nt":
            done = self.run_script(PAYLOAD, {"type": "command", "command": "cat"})
            self.assertEqual(json.loads(done.stdout), PAYLOAD)
            done = self.run_script(PAYLOAD, {"type": "command", "command": "exit 3"})
            self.assertEqual(done.returncode, 3)

    def test_the_command_runs_in_the_shells_claude_uses(self):
        self.app.mkdir(parents=True)
        script = A._write_script()
        try:
            command = A._statusline_command(A._statusline_python(), script)
        except ValueError:
            if os.environ.get("GITHUB_ACTIONS"): raise   # CI's drives have short names: it must run there
            self.skipTest("this drive has no short names for paths with spaces")
        (self.app / A.STATUSLINE_STATE).write_text("{}", encoding="utf-8")
        shells = [["/bin/sh", "-c"]] if os.name != "nt" else []
        if os.name == "nt":
            # The script's own lookup, the one it uses for a previous status line.
            chosen = runpy.run_path(str(script), run_name="statusline_under_test")["shell"]("echo")[0]
            if chosen.lower().endswith("bash.exe"): shells.append([chosen, "-c"])
            elif os.environ.get("GITHUB_ACTIONS"): self.fail("Git Bash wasn't found on the Windows runner: " + chosen)
            shells.append(["powershell.exe", "-NoProfile", "-Command"])
            self.assertEqual(len(command.split(" ")), 2, command)  # two unquoted paths, no spaces inside
        for shell in shells:
            with self.subTest(shell=shell[0]):
                done = subprocess.run(shell + [command], input=json.dumps(PAYLOAD).encode(), stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, timeout=120)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("5-hour limit: 25% left", done.stdout.decode("utf-8", "replace"))
        if os.name != "nt":
            self.assertIn(shlex.quote(str(script)), command)

    # ---- the endpoints ----
    def test_endpoints_are_guarded_and_this_machine_only(self):
        self.write({"model": "opus"})
        server = D.Server(("127.0.0.1", 0), D.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        port = server.server_address[1]

        def req(method, path, body=None, ctype="application/json", origin=None):
            headers = {"Content-Type": ctype}
            if origin: headers["Origin"] = origin
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request(method, path, body, headers); r = c.getresponse()
            status, data = r.status, json.loads(r.read() or b"{}"); c.close(); return status, data

        with patch.dict(D.BIND, {"host": "127.0.0.1", "port": port}), patch.object(D, "build_account_payload", side_effect=lambda: {"entries": []}):
            status, plan = req("GET", "/api/claude-statusline")
            self.assertEqual(status, 200); self.assertEqual(plan["state"], "off")
            self.assertEqual(req("GET", "/api/accounts")[1]["claude_statusline"], {"state": "off", "error": None})
            body = lambda **kw: json.dumps(dict({"action": "connect", "signature": plan["signature"], "confirmed": True}, **kw))
            self.assertEqual(req("POST", "/api/claude-statusline", body(), ctype="text/plain")[0], 403)
            self.assertEqual(req("POST", "/api/claude-statusline", body(), origin="https://evil.invalid")[0], 403)
            self.assertEqual(req("POST", "/api/claude-statusline", json.dumps({"action": "connect"}))[0], 400)
            self.assertEqual(req("POST", "/api/claude-statusline", body(extra=1))[0], 400)
            self.assertEqual(req("POST", "/api/claude-statusline", body(confirmed=False))[0], 400)
            with patch.object(D.Handler, "_loopback_client", return_value=False):
                self.assertEqual(req("GET", "/api/claude-statusline")[0], 403)
                self.assertEqual(req("POST", "/api/claude-statusline", body())[0], 403)
                self.assertNotIn("claude_statusline", req("GET", "/api/accounts")[1])
            self.assertEqual(self.read(), {"model": "opus"})
            status, result = req("POST", "/api/claude-statusline", body())
            self.assertEqual((status, result["state"]), (200, "connected"))
            self.assertIn("statusLine", self.read())
            c = http.client.HTTPConnection("127.0.0.1", port); c.request("GET", "/api/health")
            health = c.getresponse().read().decode(); c.close()
            self.assertNotIn("statusline", health.lower()); self.assertNotIn("settings.json", health)


if __name__ == "__main__": unittest.main()
