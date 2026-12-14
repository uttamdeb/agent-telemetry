"""The free app's one GitHub star request: the third day, once, and never in Pro."""
import datetime as dt
import http.client
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dashboard as D

DAY = dt.date(2026, 12, 14)


def day(n):
    return DAY + dt.timedelta(days=n)


class StarPromptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="telemetry-star-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        for item in (patch.object(D.N, "support_dir", return_value=self.root), patch.object(D, "STAR_PROMPT", True)):
            item.start(); self.addCleanup(item.stop)

    def state(self):
        return json.loads((self.root / D.STAR_PROMPT_FILE).read_text(encoding="utf-8"))

    def test_asks_on_the_third_day_opened_and_until_answered(self):
        seen = lambda n: D.star_prompt("seen", day(n))["show"]
        self.assertFalse(seen(0)); self.assertFalse(seen(0))  # the same day twice is one day
        self.assertFalse(seen(1))
        self.assertTrue(seen(5))  # days of use, not consecutive days
        self.assertTrue(seen(5)); self.assertTrue(seen(9))  # it keeps asking until answered
        self.assertEqual(self.state(), {"days": ["2026-12-14", "2026-12-15", "2026-12-19"], "done": False})

    def test_either_answer_ends_it_for_good(self):
        for n in range(3): D.star_prompt("seen", day(n))
        self.assertEqual(D.star_prompt("done", day(2)), {"show": False})
        self.assertTrue(self.state()["done"])
        for n in (2, 3, 40): self.assertFalse(D.star_prompt("seen", day(n))["show"])
        # Answering before the third day also ends it: the dates stop growing.
        (self.root / D.STAR_PROMPT_FILE).unlink()
        D.star_prompt("seen", day(0)); D.star_prompt("done", day(0))
        for n in (1, 2, 3): self.assertFalse(D.star_prompt("seen", day(n))["show"])
        self.assertEqual(self.state(), {"days": ["2026-12-14"], "done": True})

    def test_pro_and_other_imports_never_ask_or_write(self):
        with patch.object(D, "STAR_PROMPT", False):
            for n in range(5): self.assertEqual(D.star_prompt("seen", day(n)), {"show": False})
            self.assertEqual(D.star_prompt("done", day(5)), {"show": False})
        self.assertFalse((self.root / D.STAR_PROMPT_FILE).exists())

    def test_the_module_default_is_off_and_only_main_turns_it_on(self):
        source = Path(D.__file__).read_text(encoding="utf-8")
        self.assertIn("\nSTAR_PROMPT = False\n", source)
        with patch.object(D, "STAR_PROMPT", False), patch("argparse.ArgumentParser.parse_args", side_effect=SystemExit(0)):
            with self.assertRaises(SystemExit): D.main()
            self.assertTrue(D.STAR_PROMPT)

    def test_bad_state_and_actions(self):
        with self.assertRaises(ValueError): D.star_prompt("star", DAY)
        with self.assertRaises(ValueError): D.star_prompt(None, DAY)
        (self.root / D.STAR_PROMPT_FILE).write_text(json.dumps(
            {"days": ["2026-12-01", "nope", 7, "2026-12-01", "<b>"], "done": "yes"}), encoding="utf-8")
        self.assertFalse(D.star_prompt("seen", day(0))["show"])  # "done" must be exactly true
        self.assertEqual(self.state(), {"days": ["2026-12-01", "2026-12-14"], "done": False})
        (self.root / D.STAR_PROMPT_FILE).write_text("[not json", encoding="utf-8")
        self.assertFalse(D.star_prompt("seen", day(0))["show"])
        self.assertEqual(self.state(), {"days": ["2026-12-14"], "done": False})

    def test_an_answer_that_cannot_be_saved_means_not_asking(self):
        for n in range(2): D.star_prompt("seen", day(n))
        err = io.StringIO()
        with patch.object(D.N, "_write", side_effect=PermissionError("read-only")), patch("sys.stderr", err):
            self.assertEqual(D.star_prompt("seen", day(2)), {"show": False})
        self.assertIn("[star prompt] couldn't save its state: PermissionError", err.getvalue())

    def test_endpoint_is_guarded_and_this_machine_only(self):
        server = D.Server(("127.0.0.1", 0), D.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        port = server.server_address[1]

        def req(body, ctype="application/json", origin=None, client=None):
            headers = {"Content-Type": ctype}
            if origin: headers["Origin"] = origin
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request("POST", "/api/star-prompt", body, headers); r = c.getresponse()
            status, data = r.status, json.loads(r.read() or b"{}"); c.close(); return status, data

        with patch.dict(D.BIND, {"host": "127.0.0.1", "port": port}):
            self.assertEqual(req('{"action":"seen"}'), (200, {"show": False}))
            self.assertEqual(req('{"action":"seen"}', ctype="text/plain")[0], 403)
            self.assertEqual(req('{"action":"seen"}', origin="https://evil.invalid")[0], 403)
            self.assertEqual(req('{"action":"seen","extra":1}')[0], 400)
            self.assertEqual(req('{"action":"maybe"}')[0], 400)
            self.assertEqual(req('[]')[0], 400)
            with patch.object(D.Handler, "_loopback_client", return_value=False):
                self.assertEqual(req('{"action":"done"}')[0], 403)
            self.assertFalse(self.state()["done"])
            self.assertEqual(req('{"action":"done"}'), (200, {"show": False}))
            self.assertTrue(self.state()["done"])
            # Health and the dashboard data never carry it.
            c = http.client.HTTPConnection("127.0.0.1", port); c.request("GET", "/api/health")
            health = c.getresponse().read().decode().lower(); c.close()
            self.assertNotIn("star_prompt", health); self.assertNotIn("star-prompt", health)


if __name__ == "__main__": unittest.main()
