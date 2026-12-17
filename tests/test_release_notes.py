"""Release notes state and opt-in GitHub fetch behavior."""

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import native
import release_notes as RN


def _release(tag, body="Release notes", **extra):
    value = {
        "tag_name": tag,
        "name": "AgentTelemetry " + tag,
        "published_at": "2026-10-19T12:00:00Z",
        "draft": False,
        "prerelease": False,
        "html_url": "https://evil.example/should-not-be-used",
        "body": body,
    }
    value.update(extra)
    return value


def _limited(request):
    raise urllib.error.HTTPError(request.full_url, 403, "rate limit exceeded", {}, io.BytesIO(b"private"))


def _moved(location):
    def reply(request):
        raise urllib.error.HTTPError(request.full_url, 302, "Found", {"Location": location}, None)
    return reply


def _feed(*entries):
    """An Atom releases feed: each entry is a tag, or (href, title) for an entry with a link of its own."""
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en-US">']
    for item in entries:
        href, title = item if isinstance(item, tuple) else (RN._RELEASE_ROOT + item, "AgentTelemetry " + item)
        parts.append('<entry><id>tag:github.com,2008:Repository/1/%s</id><updated>2026-12-10T21:02:40Z</updated>'
                     '<link rel="alternate" type="text/html" href="%s"/><title>%s</title>'
                     '<content type="html">&lt;p&gt;ignored&lt;/p&gt;</content></entry>' % (title, href, title))
    parts.append("</feed>")
    return ("raw", "".join(parts).encode("utf-8"))


def _notes_url(tag):
    version = RN._release_tag_version(tag)[0].split("-")[0]
    return "https://raw.githubusercontent.com/uttamdeb/agent-telemetry/%s/docs/releases/v%s.md" % (tag, version)


class _Response:
    def __init__(self, value, url, *, raw=None, status=200, headers=None):
        if raw is None:
            raw = json.dumps(value, ensure_ascii=True).encode("utf-8")
        self.raw = raw
        self.url = url
        self.status = status
        self.headers = headers or {"Content-Length": str(len(raw))}
        self.closed = False

    def geturl(self):
        return self.url

    def getcode(self):
        return self.status

    def read(self, limit):
        return self.raw[:limit]

    def close(self):
        self.closed = True


class _FakeOpener:
    def __init__(self, replies, urls):
        self.replies = list(replies)
        self.urls = urls

    def open(self, request, timeout):
        self.urls.append(request.full_url)
        self.assertions(request, timeout)
        reply = self.replies.pop(0)
        if callable(reply):
            return reply(request)
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, tuple) and reply and reply[0] == "raw":
            return _Response({}, request.full_url, raw=reply[1], headers=reply[2] if len(reply) > 2 else None)
        if isinstance(reply, tuple) and reply and reply[0] == "redirect":
            return _Response(reply[2], reply[1])
        return _Response(reply, request.full_url)

    @staticmethod
    def assertions(request, timeout):
        if timeout != 8:
            raise AssertionError("release requests must use the short timeout")
        headers = {key.lower(): value for key, value in request.header_items()}
        if "authorization" in headers:
            raise AssertionError("release requests must not send credentials")


class ReleaseNotesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="telemetry-release-notes-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.support = self.root / "AgentTelemetryNative"
        self.ledger = self.root / "ledger"
        self.app = self.root / "application"
        item = patch.object(native, "support_dir", return_value=self.support)
        item.start()
        self.addCleanup(item.stop)
        self.path = self.support / "release-notes.json"

    def client(self, version="v2.0.0", app=None):
        return RN.ReleaseNotes(self.app if app is None else app, {"git": True, "describe": version})

    def api(self, *replies):
        urls = []
        opener = _FakeOpener(replies, urls)
        built = []

        def build(*handlers):
            built.append(handlers)
            return opener

        patcher = patch.object(RN.urllib.request, "build_opener", side_effect=build)
        patcher.start()
        self.addCleanup(patcher.stop)
        return urls, built, opener

    def test_first_install_baseline_and_check_before_claim(self):
        client = self.client("v2.0.0")
        before = client.status()
        self.assertFalse(before["pending"])
        self.assertFalse(self.support.exists(), "offline status must not create preference files")

        urls, built, _ = self.api(_release("v2.0.0"))
        checked = client.check()
        self.assertEqual(checked["status"], "available")
        self.assertFalse(checked["update_available"])
        self.assertEqual(len(urls), 1, "the running release is reused when it is the latest release")
        self.assertEqual(checked["download_url"], RN._RELEASE_ROOT + "v2.0.0")
        self.assertTrue(built)
        self.assertIsInstance(built[0][0], RN.urllib.request.ProxyHandler)
        self.assertEqual(built[0][0].proxies, {})
        self.assertTrue(any(isinstance(handler, RN._NoRedirect) for handler in built[0]))

        # A clicked check establishes the install baseline; the following open
        # of this same app version must not produce a popup.
        restarted = self.client("v2.0.0")
        self.assertFalse(restarted.claim()["pending"])
        self.assertFalse(restarted.claim()["pending"])

    def test_upgrade_claim_survives_restart_and_shown_acknowledges_once(self):
        self.client("v1.8.0").claim()
        current = self.client("v2.0.0")
        first = current.claim()
        self.assertTrue(first["pending"])
        self.assertRegex(first["claim"], r"^[0-9a-f]{64}$")
        self.assertEqual(first["release"]["availability"], "unavailable")
        self.assertTrue(current.status()["pending"])

        # Restarting the dashboard while a popup is already being displayed
        # cannot produce a second popup for the same version.
        duplicate = self.client("v2.0.0").claim()
        self.assertFalse(duplicate["pending"])
        self.assertIsNone(duplicate["claim"])

        shown = current.shown(first["claim"])
        self.assertTrue(shown["shown"])
        self.assertFalse(self.client("v2.0.0").claim()["pending"])
        with self.assertRaises(RN.ReleaseNotesError):
            current.shown(first["claim"])

    def test_older_running_backend_cannot_erase_newer_version_claim(self):
        older = self.client("v1.0.0")
        older.claim()
        newer = self.client("v2.0.0")
        claim = newer.claim()
        self.assertTrue(claim["pending"])

        self.assertFalse(older.claim()["pending"])
        self.assertTrue(newer.shown(claim["claim"])["shown"])

    def test_concurrent_claims_issue_one_popup_claim(self):
        self.client("v1.0.0").claim()
        client = self.client("v2.0.0")
        barrier = threading.Barrier(3)
        results = []
        errors = []

        def run():
            try:
                barrier.wait(timeout=5)
                results.append(client.claim())
            except Exception as exc:  # collected so the worker failure is visible to unittest
                errors.append(exc)

        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        barrier.wait(timeout=5)
        for thread in threads:
            thread.join(timeout=10)
        self.assertFalse(errors)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(sum(1 for item in results if item["pending"]), 1)
        self.assertEqual(len({item["claim"] for item in results if item["claim"]}), 1)

    def test_expired_or_abandoned_claim_can_be_retried_and_old_claim_cannot_ack(self):
        self.client("v1.0.0").claim()
        client = self.client("v2.0.0")
        with patch.object(RN.time, "time", return_value=1000):
            first = client.claim()
        with patch.object(RN.time, "time", return_value=1121):
            second = client.claim()
            self.assertTrue(second["pending"])
            self.assertNotEqual(first["claim"], second["claim"])
            with self.assertRaises(RN.ReleaseNotesError):
                client.shown(first["claim"])
            self.assertTrue(client.shown(second["claim"])["shown"])

    def test_rollback_does_not_repeat_an_already_seen_version(self):
        self.client("v1.0.0").claim()
        version_two = self.client("v2.0.0")
        claim = version_two.claim()
        version_two.shown(claim["claim"])

        rollback = self.client("v1.0.0").claim()
        self.assertFalse(rollback["pending"])
        # Returning to the highest acknowledged version does not show it again.
        self.assertFalse(self.client("v2.0.0").claim()["pending"])

    def test_unknown_dev_and_prerelease_versions_never_create_false_popup(self):
        for version in (None, "main", "v2.0.0-rc.1", "v2.0.0+local"):
            with self.subTest(version=version):
                result = self.client(version).claim()
                self.assertFalse(result["pending"])
                self.assertIsNone(result["claim"])
                self.assertIsNone(result["current_version"])
        self.assertFalse(self.support.exists())

        urls, _, _ = self.api(_release("v3.0.0"))
        result = self.client("v3.0.0-rc.1").check()
        self.assertEqual(len(urls), 1)
        self.assertFalse(result["update_available"], "a prerelease/dev build is not compared as a stable version")
        self.assertIsNone(result["release"])

    def test_numeric_version_comparison_and_running_notes_are_independent_of_latest(self):
        current = self.client("v2.9.0-3-g1234abcd")
        urls, _, _ = self.api(_release("v2.10.0", "Newer stable"),
                              _release("v2.9.0", "Currently running"))
        result = current.check()
        self.assertEqual(result["current_version"], "2.9.0")
        self.assertTrue(result["update_available"], "2.10.0 must compare greater than 2.9.0 numerically")
        self.assertEqual(result["latest"]["tag"], "v2.10.0")
        self.assertEqual(result["release"]["body"], "Currently running")
        self.assertEqual(result["download_url"], RN._RELEASE_ROOT + "v2.10.0")
        self.assertEqual(urls, [
            RN._API_ROOT + "/releases/latest",
            RN._API_ROOT + "/releases/tags/v2.9.0",
        ])

    def test_api_release_text_is_bounded_and_only_canonical_release_urls_are_used(self):
        body = "<b>Release notes are text</b>\x00\n" + ("x" * 49_000)
        urls, _, _ = self.api(_release("v2.0.0", body))
        result = self.client("2.0.0").check()
        release = result["release"]
        self.assertEqual(urls, [RN._API_ROOT + "/releases/latest"])
        self.assertEqual(release["url"], RN._RELEASE_ROOT + "v2.0.0")
        self.assertNotIn("evil.example", release["url"])
        self.assertTrue(release["truncated"])
        self.assertLessEqual(len(release["body"]), RN._MAX_BODY_CHARS)
        self.assertTrue(release["body"].startswith("<b>Release notes are text</b> "))
        self.assertEqual(release["availability"], "available")

    def test_empty_notes_are_explicit_and_missing_v_tag_falls_back_to_unprefixed_tag(self):
        self.api(_release("2.0.0", None))
        result = self.client("v2.0.0").check()
        self.assertTrue(result["release"]["empty"])
        self.assertEqual(result["release"]["body"], "")

        # A packaged version string may omit the tag's v prefix. A 404 is
        # expected for the first spelling, then the exact stable equivalent is tried.
        class NotFound:
            def __call__(self, request):
                raise urllib.error.HTTPError(request.full_url, 404, "not found", {}, io.BytesIO())

        urls, _, _ = self.api(_release("v2.1.0"), NotFound(), _release("2.0.0", "Exact release"))
        result = self.client("2.0.0").check()
        self.assertEqual(result["release"]["body"], "Exact release")
        self.assertEqual(urls[-2:], [
            RN._API_ROOT + "/releases/tags/2.0.0",
            RN._API_ROOT + "/releases/tags/v2.0.0",
        ])

    def test_packaged_version_links_to_the_v_prefixed_release_page(self):
        # Packaged apps (the DMG, the EXE, Pro) report "2.2.0"; the public tag is v2.2.0.
        for version in ("2.2.0", "v2.2.0"):
            release = self.client(version).status()["release"]
            self.assertEqual(release["url"], RN._RELEASE_ROOT + "v2.2.0")
            self.assertEqual(release["availability"], "unavailable")

    def test_network_and_rate_limit_failures_keep_cached_notes_and_safe_errors(self):
        client = self.client("v2.0.0")
        self.api(_release("v2.0.0", "Cached release"))
        first = client.check()
        self.assertEqual(first["status"], "available")
        saved = self.path.read_bytes()

        def rate_limited(request):
            raise urllib.error.HTTPError(request.full_url, 429, "rate limit", {}, io.BytesIO(b"private"))

        self.api(rate_limited, rate_limited)
        second = client.check()
        self.assertEqual(second["status"], "unavailable")
        self.assertEqual(second["latest"]["body"], "Cached release")
        self.assertEqual(second["release"]["body"], "Cached release")
        self.assertIn("rate limited", second["error"])
        self.assertNotIn("private", second["error"])
        self.assertEqual(self.path.read_bytes(), saved, "a failed check must retain the previous cache")

    def test_malformed_oversized_and_redirected_responses_are_unavailable(self):
        cases = (
            (b"{broken", None),
            (b"{}", {"Content-Length": str(RN._MAX_API_BYTES + 1)}),
            (b"x" * (RN._MAX_API_BYTES + 1), None),
        )
        for raw, headers in cases:
            with self.subTest(length=len(raw), headers=headers):
                if headers is None:
                    self.api(("raw", raw))
                else:
                    self.api(("raw", raw, headers))
                result = self.client("dev-build").check()
                self.assertEqual(result["status"], "unavailable")
                self.assertIn("GitHub", result["error"])

        self.api(("redirect", "https://evil.example/releases", _release("v3.0.0")))
        result = self.client("dev-build").check()
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("redirected", result["error"])

        self.api(_release("https://evil.example/tag/v3.0.0"))
        result = self.client("dev-build").check()
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("unsupported release tag", result["error"])

    def test_corrupt_state_is_preserved_and_explicit_check_returns_safe_failure(self):
        self.support.mkdir(parents=True)
        self.path.write_bytes(b"{broken state")
        original = self.path.read_bytes()
        status = self.client("v2.0.0").status()
        self.assertIn("corrupt", status["error"])
        self.assertEqual(self.path.read_bytes(), original)
        with self.assertRaises(RN.ReleaseNotesError):
            self.client("v2.0.0").claim()

        self.api(_release("v2.0.0"))
        result = self.client("v2.0.0").check()
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["release"]["tag"], "v2.0.0")
        self.assertIn("corrupt", result["error"])
        self.assertEqual(self.path.read_bytes(), original)

    def test_offline_methods_never_construct_a_network_client_or_touch_ledger(self):
        client = self.client("v1.0.0")
        with patch.object(RN.urllib.request, "build_opener", side_effect=AssertionError("offline method used network")):
            client.status()
            initial = client.claim()
            self.assertFalse(initial["pending"])
            with self.assertRaises(RN.ReleaseNotesError):
                client.shown("0" * 64)
        self.assertFalse(self.ledger.exists())
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(set(saved), {"version", "installs"})
        self.assertNotIn(str(self.app), self.path.read_text(encoding="utf-8"))
        self.assertFalse(any(self.ledger.iterdir()) if self.ledger.exists() else False)



class UpdateChannelTests(unittest.TestCase):
    """Stable or beta: what each offers, where the pick is kept, and that betas never enter older state."""

    setUp = ReleaseNotesTests.setUp
    client = ReleaseNotesTests.client
    api = ReleaseNotesTests.api

    def packaged(self, version):
        return RN.ReleaseNotes(self.app, {"git": False, "describe": version})

    def beta(self, tag, **extra):
        return _release(tag, "Beta notes " + tag, prerelease=True, **extra)

    def test_versions_order_betas_before_their_release_and_reject_other_suffixes(self):
        tags = ["v2.3.6", "v2.3.7-beta.1", "v2.3.7-beta.2", "v2.3.7", "v2.3.8-beta.1", "v2.10.0-beta.1"]
        orders = [RN._release_tag_version(tag)[1] for tag in tags]
        self.assertEqual(orders, sorted(orders))
        self.assertEqual(RN._release_tag_version("v2.3.7-beta.2")[0], "2.3.7-beta.2")
        for tag in ("v2.3.7-rc.1", "v2.3.7-beta.0", "v2.3.7-beta", "v02.3.7", "v2.3.7-beta.1-4-gabcdef1", None):
            with self.subTest(tag=tag):
                self.assertIsNone(RN._release_tag_version(tag))
        for describe, expected in (("v2.3.7-beta.1", "2.3.7-beta.1"), ("v2.3.7-beta.1-4-gabcdef1-dirty", "2.3.7-beta.1"),
                                   ("2.3.7", "2.3.7"), ("v2.3.0-12-g0bb26d6", "2.3.0")):
            with self.subTest(describe=describe):
                self.assertEqual(RN._running_version({"describe": describe})[0], expected)
        for describe in ("v2.3.7-rc.1", "main", "", None):
            self.assertIsNone(RN._running_version({"describe": describe}))

    def test_the_pick_is_saved_strictly_and_a_bad_one_is_refused(self):
        self.assertIsNone(RN.channel_choice())
        self.assertEqual(RN.set_channel("beta"), "beta")
        self.assertEqual(RN.channel_choice(), "beta")
        saved = self.support / "update-channel.json"
        self.assertEqual(json.loads(saved.read_text()), {"version": 1, "channel": "beta"})
        if os.name != "nt":
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        RN.set_channel("stable")
        self.assertEqual(RN.channel_choice(), "stable")
        for bad in ("nightly", "", None, ["beta"]):
            with self.subTest(bad=bad), self.assertRaises(RN.ReleaseNotesError):
                RN.set_channel(bad)
        self.assertEqual(RN.channel_choice(), "stable", "a refused pick changes nothing")
        saved.write_text('{"version":1,"channel":"nightly"}')
        with self.assertRaises(RN.ReleaseNotesError):
            RN.channel_choice()
        status = self.packaged("v2.3.7-beta.1").status()
        self.assertEqual(status["channel"], "beta", "an unreadable pick falls back to what the build is")
        self.assertIn("Pick the channel again", status["channel_error"])
        RN.set_channel("beta")
        self.assertEqual(RN.channel_choice(), "beta", "picking again replaces an unreadable setting")

    def test_a_beta_build_follows_beta_until_picked_otherwise_and_is_offered_the_newest_beta(self):
        client = self.packaged("v2.3.7-beta.1")
        offline = client.status()
        self.assertEqual((offline["channel"], offline["channel_choice"]), ("beta", None))
        self.assertEqual(offline["running_version"], "2.3.7-beta.1")
        urls, _, _ = self.api(_release("v2.3.0"), [
            {**self.beta("v2.3.9-beta.1"), "draft": True},
            self.beta("v2.3.8-beta.1"),
            _release("v2.3.0"),
            {"tag_name": "replay-assets", "draft": False, "prerelease": False},
            self.beta("v2.3.7-beta.1"),
        ])
        result = client.check()
        self.assertEqual(urls, [RN._API_ROOT + "/releases/latest", RN._API_ROOT + "/releases?per_page=10"])
        self.assertEqual(result["status"], "available")
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest"]["tag"], "v2.3.8-beta.1", "a draft is never offered")
        self.assertEqual(result["download_url"], RN._RELEASE_ROOT + "v2.3.8-beta.1")
        self.assertEqual((result["channel"], result["stable_version"]), ("beta", "2.3.0"))
        # Betas are offered, never stored: the state file keeps the shape older versions read.
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        for entry in saved["installs"].values():
            self.assertEqual(list(entry["releases"]), ["v2.3.0"])
            self.assertEqual(entry["latest_key"], "v2.3.0")
        self.assertIsNotNone(RN._load())

    def test_on_stable_a_newer_beta_stays_and_an_older_version_is_never_offered(self):
        RN.set_channel("stable")
        urls, _, _ = self.api(_release("v2.3.0"))
        result = self.packaged("v2.3.7-beta.1").check()
        self.assertEqual(urls, [RN._API_ROOT + "/releases/latest"], "the stable channel never lists betas")
        self.assertFalse(result["update_available"])
        self.assertTrue(result["ahead_of_stable"])
        self.assertEqual((result["channel"], result["channel_choice"]), ("stable", "stable"))
        # Its own release on stable is an update for the beta of the same number.
        self.api(_release("v2.3.7"))
        result = self.packaged("v2.3.7-beta.1").check()
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest"]["tag"], "v2.3.7")
        self.assertFalse(result["ahead_of_stable"])

    def test_a_bare_version_newer_than_stable_is_a_beta_build_and_a_stable_one_never_lists(self):
        # The editor's backend and the Python package report a bare version, beta or not.
        missing = lambda: urllib.error.HTTPError("x", 404, "missing", {}, io.BytesIO(b""))
        # The latest stable release, its own notes under both tag spellings (none: it is a beta), the listing.
        urls, _, _ = self.api(_release("v2.3.0"), missing(), missing(), [self.beta("v2.3.8-beta.1"), _release("v2.3.0")])
        result = self.packaged("2.3.7").check()
        self.assertEqual(urls[-1], RN._API_ROOT + "/releases?per_page=10")
        self.assertEqual(result["channel"], "beta")
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest"]["tag"], "v2.3.8-beta.1")

        urls, _, _ = self.api(_release("v2.3.1"), _release("v2.3.0"))
        result = self.packaged("2.3.0").check()
        self.assertNotIn(RN._API_ROOT + "/releases?per_page=10", urls)
        self.assertEqual(result["channel"], "stable")
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest"]["tag"], "v2.3.1")

    def test_a_windows_beta_is_offered_its_later_betas_and_then_its_release(self):
        # The Windows EXE reports its tag without the "v" (BUILD-INFO.json). Reporting a bare 2.3.7, its
        # beta 2 counted as the finished release and was offered neither 2.3.7 beta 3 nor 2.3.7.
        urls, _, _ = self.api(_release("v2.3.0"), [self.beta("v2.3.7-beta.3"), self.beta("v2.3.7-beta.2"), _release("v2.3.0")])
        result = self.packaged("2.3.7-beta.2").check()
        self.assertEqual(urls[-1], RN._API_ROOT + "/releases?per_page=10")
        self.assertEqual((result["channel"], result["running_version"]), ("beta", "2.3.7-beta.2"))
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest"]["tag"], "v2.3.7-beta.3")

        self.api(_release("v2.3.7"), [_release("v2.3.7"), self.beta("v2.3.7-beta.3")])
        result = self.packaged("2.3.7-beta.2").check()
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest"]["tag"], "v2.3.7")

        self.api(_release("v2.3.7"), _release("v2.3.7"))
        self.assertFalse(self.packaged("2.3.7").check()["update_available"])

    def test_on_beta_a_newer_stable_release_wins_and_a_failed_listing_keeps_the_stable_answer(self):
        RN.set_channel("beta")
        self.api(_release("v2.4.0"), [self.beta("v2.4.0-beta.2"), _release("v2.4.0")])
        result = self.packaged("v2.4.0-beta.1").check()
        self.assertEqual(result["latest"]["tag"], "v2.4.0")
        self.assertTrue(result["update_available"])

        self.api(_release("v2.4.0"), urllib.error.HTTPError("x", 503, "busy", {}, io.BytesIO(b"")))
        result = self.packaged("v2.4.0-beta.1").check()
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["latest"]["tag"], "v2.4.0")
        self.assertIn("temporarily unavailable", result["error"])

        # A listing that is not a list is refused, not half-read.
        self.api(_release("v2.3.0"), {"tag_name": "v9.0.0-beta.1"})
        result = self.packaged("v2.3.7-beta.1").check()
        self.assertFalse(result["update_available"])
        self.assertIn("invalid release information", result["error"])


class RateLimitFallbackTests(unittest.TestCase):
    """GitHub's API allows 60 requests an hour per network without signing in. When it refuses, the check reads
    github.com's own pages instead: shown, never stored, and the API is not asked again in that check."""

    setUp = ReleaseNotesTests.setUp
    api = ReleaseNotesTests.api

    def packaged(self, version):
        return RN.ReleaseNotes(self.app, {"git": False, "describe": version})

    def saved_releases(self):
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        return [(list(entry["releases"]), entry.get("latest_key")) for entry in saved["installs"].values()]

    def test_stable_check_reads_the_latest_redirect_the_feed_and_the_notes_files(self):
        RN.set_channel("stable")
        urls, _, _ = self.api(
            _limited,
            _moved(RN._RELEASE_ROOT + "v2.3.1"), ("raw", "## 2.3.1\n\nFixed things.\n".encode()),
            _feed("v2.3.2-beta.1", "v2.3.0"), ("raw", "## 2.3.0\n\nFirst.\n".encode()),
        )
        result = self.packaged("v2.3.0").check()
        self.assertEqual(urls, [RN._API_ROOT + "/releases/latest", RN._WEB_LATEST, _notes_url("v2.3.1"),
                                RN._WEB_FEED, _notes_url("v2.3.0")], "the API is asked once, then never again")
        self.assertEqual(result["status"], "available")
        self.assertNotIn("error", result, "the fallback answered, so nothing failed")
        self.assertTrue(result["update_available"])
        self.assertEqual(result["latest"]["tag"], "v2.3.1")
        self.assertEqual(result["latest"]["body"], "## 2.3.1\n\nFixed things.")
        self.assertEqual(result["latest"]["url"], RN._RELEASE_ROOT + "v2.3.1")
        self.assertIsNone(result["latest"]["published_at"])
        self.assertEqual(result["download_url"], RN._RELEASE_ROOT + "v2.3.1")
        self.assertEqual((result["release"]["tag"], result["release"]["body"]), ("v2.3.0", "## 2.3.0\n\nFirst."))
        self.assertEqual(result["release"]["published_at"], "2026-12-10T21:02:40Z")
        self.assertEqual(self.saved_releases(), [([], None)], "a page-read release is never stored")

    def test_beta_check_offers_the_newest_release_in_the_feed(self):
        urls, _, _ = self.api(
            _limited,
            _moved(RN._RELEASE_ROOT + "v2.3.0"), ("raw", b"stable notes"),
            _feed("v2.3.10-beta.1", "v2.3.11-beta.1", "v2.3.9-beta.1"), ("raw", b"beta notes"),
        )
        result = self.packaged("v2.3.9-beta.1").check()
        self.assertEqual(urls[-2:], [RN._WEB_FEED, _notes_url("v2.3.11-beta.1")])
        self.assertEqual(sum(url.startswith(RN._API_ROOT) for url in urls), 1)
        self.assertEqual((result["status"], result["channel"], result["stable_version"]), ("available", "beta", "2.3.0"))
        self.assertNotIn("error", result)
        self.assertTrue(result["update_available"])
        self.assertEqual((result["latest"]["tag"], result["latest"]["body"]), ("v2.3.11-beta.1", "beta notes"))
        self.assertEqual(result["latest"]["name"], "AgentTelemetry v2.3.11-beta.1")

    def test_the_api_running_out_midway_moves_the_rest_of_the_check_to_the_pages(self):
        urls, _, _ = self.api(_release("v2.3.0"), _limited, _feed("v2.3.11-beta.1"), ("raw", b"beta notes"))
        result = self.packaged("v2.3.9-beta.1").check()
        self.assertEqual(urls, [RN._API_ROOT + "/releases/latest", RN._API_ROOT + "/releases?per_page=10",
                                RN._WEB_FEED, _notes_url("v2.3.11-beta.1")])
        self.assertNotIn("error", result)
        self.assertEqual(result["latest"]["tag"], "v2.3.11-beta.1")
        self.assertEqual(self.saved_releases(), [(["v2.3.0"], "v2.3.0")], "the API's own answer is still stored")

    def test_only_our_own_release_links_count_and_a_feed_with_a_doctype_is_refused(self):
        RN.set_channel("beta")
        self.api(_limited, _moved(RN._RELEASE_ROOT + "v2.3.0"), ("raw", b"stable"), _feed(
            ("https://evil.example/uttamdeb/agent-telemetry/releases/tag/v9.0.0", "Evil"),
            (RN._RELEASE_ROOT + "v9.0.0-rc.1", "Not a release tag"),
            (RN._RELEASE_ROOT + "v9.0.0%2F..%2Fx", "Odd"),
            "v2.3.11-beta.1",
        ), ("raw", b"beta notes"))
        result = self.packaged("v2.3.9-beta.1").check()
        self.assertEqual(result["latest"]["tag"], "v2.3.11-beta.1")

        bomb = b'<?xml version="1.0"?><!DOCTYPE feed [<!ENTITY a "aaaa">]><feed xmlns="http://www.w3.org/2005/Atom">&a;</feed>'
        urls, _, _ = self.api(_limited, _moved(RN._RELEASE_ROOT + "v2.3.0"), ("raw", b"stable"), ("raw", bomb))
        result = self.packaged("v2.3.9-beta.1").check()
        self.assertEqual(len(urls), 4)
        self.assertEqual(result["latest"]["tag"], "v2.3.0", "the stable answer stands")
        self.assertIn("rate limited", result["error"])

    def test_pages_that_fail_or_point_elsewhere_leave_the_rate_limit_error_and_the_saved_notes(self):
        client = self.packaged("v2.0.0")
        self.api(_release("v2.0.0", "Saved notes"))
        self.assertEqual(client.check()["status"], "available")
        saved = self.path.read_bytes()
        for elsewhere in (_moved("https://evil.example/releases/tag/v3.0.0"), _moved(RN._RELEASE_ROOT + "v3.0.0-beta.1"),
                          _moved(RN._RELEASE_ROOT + "v3.0.0?x=1"), _moved(""), _limited,
                          urllib.error.URLError("offline"), ("raw", b"a page, not a redirect")):
            with self.subTest(reply=elsewhere):
                urls, _, _ = self.api(_limited, elsewhere)
                result = client.check()
                self.assertEqual(len(urls), 2, "nothing more is asked once the pages fail too")
                self.assertEqual(result["status"], "unavailable")
                self.assertIn("rate limited", result["error"])
                self.assertEqual((result["latest"]["body"], result["release"]["body"]), ("Saved notes", "Saved notes"))
                self.assertEqual(self.path.read_bytes(), saved)

    def test_notes_that_cannot_be_read_keep_the_saved_copy_or_stay_unavailable(self):
        client = self.packaged("v2.0.0")
        self.api(_release("v2.0.0", "Saved notes"))
        client.check()
        missing = urllib.error.HTTPError("x", 404, "missing", {}, io.BytesIO(b""))
        self.api(_limited, _moved(RN._RELEASE_ROOT + "v2.0.0"), missing)
        result = client.check()
        self.assertNotIn("error", result)
        self.assertEqual((result["latest"]["body"], result["release"]["body"]), ("Saved notes", "Saved notes"))

        self.api(_limited, _moved(RN._RELEASE_ROOT + "v2.1.0"), ("raw", b"\xff\xfe not utf-8"), _feed())
        result = client.check()
        self.assertTrue(result["update_available"])
        self.assertEqual((result["latest"]["tag"], result["latest"]["availability"]), ("v2.1.0", "unavailable"))
        self.assertEqual(result["latest"]["body"], "", "unreadable notes are never shown as text")

    def test_the_rate_limit_is_recognised_on_403_and_429_only(self):
        for code, limited in ((403, True), (429, True), (404, False), (500, False), (503, False)):
            def reply(request, code=code):
                raise urllib.error.HTTPError(request.full_url, code, "x", {}, io.BytesIO(b""))
            with self.subTest(code=code):
                self.api(reply)
                with self.assertRaises(RN._APIError) as caught:
                    RN._fetch_json(RN._API_ROOT + "/releases/latest")
                self.assertEqual(caught.exception.limited, limited)


if __name__ == "__main__":
    unittest.main()
