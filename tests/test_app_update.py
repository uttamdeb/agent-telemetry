"""One-click updates for packaged copies: the service's download and checks, the app hand-over files, the Windows
installer start and the HTTP routes. Isolated folders and fake network only."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native as N
import app_update as UI
from windows import self_update as WS

TAG = "v2.3.9-beta.1"
NAME = "AgentTelemetry-2.3.9-beta.1-macos-arm64.dmg"
PAYLOAD = b"fixture installer bytes" * 1000
SHA = hashlib.sha256(PAYLOAD).hexdigest()
BASE = "https://github.com/uttamdeb/agent-telemetry/releases/download/" + TAG + "/"


def release(**changes):
    value = {"tag_name": TAG, "draft": False, "assets": [
        {"name": NAME, "size": len(PAYLOAD), "digest": "sha256:" + SHA, "browser_download_url": BASE + NAME},
        {"name": "SHA256SUMS.txt", "size": 100, "browser_download_url": BASE + "SHA256SUMS.txt"},
    ]}
    value.update(changes)
    return value


class Controls(unittest.TestCase):
    """A private native support folder with a running app of generation "g1"."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="telemetry-update-tests-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # A real absolute path from this folder: "/x/..." is not absolute on Windows (Python 3.13).
        self.download_path = str(self.root / NAME)
        item = patch.object(N, "support_dir", return_value=self.root / "controls")
        item.start()
        self.addCleanup(item.stop)

    def run_app(self, generation="g1", supports=True):
        N._write("native-control.json", {"enabled": True, "generation": generation})
        N._write("native-status.json", {"generation": generation, "pid": 1, "time": time.time()})
        if supports:
            N.announce_update_support(generation)


class HandOverTests(Controls):
    def test_request_reaches_only_the_running_app_that_can_install_once(self):
        self.assertIsNone(N.request_update(self.download_path, SHA, TAG), "no app is running")
        self.run_app(supports=False)
        self.assertFalse(N.update_supported())
        self.assertIsNone(N.request_update(self.download_path, SHA, TAG), "the app did not say it can install")
        self.run_app()
        self.assertTrue(N.update_supported())
        for sha, tag in (("A" * 64, TAG), (SHA, "2.3.9"), (SHA, "v2.3.9-rc.1"), (None, TAG)):
            self.assertIsNone(N.request_update(self.download_path, sha, tag))
        request_id = N.request_update(self.download_path, SHA, TAG)
        self.assertTrue(request_id)
        self.assertIsNone(N.take_update_request("g2"), "another generation took the request")
        taken = N.take_update_request("g1")
        self.assertEqual((taken["path"], taken["sha256"], taken["tag"], taken["id"]),
                         (self.download_path, SHA, TAG, request_id))
        self.assertIsNone(N.take_update_request("g1"), "the request was taken twice")

    def test_withdraw_is_bound_to_its_request_id(self):
        self.run_app()
        first = N.request_update(self.download_path, SHA, TAG)
        second = N.request_update(self.download_path, SHA, TAG)
        self.assertNotEqual(first, second)
        self.assertFalse(N.withdraw_update_request(first), "an old withdraw must not remove the newer request")
        self.assertEqual(N.update_request()["id"], second, "the newer request is gone")
        self.assertTrue(N.withdraw_update_request(second))
        self.assertEqual(N.update_request(), {})
        self.assertFalse(N.withdraw_update_request(second), "a second withdraw finds nothing")

    def test_a_stale_heartbeat_or_a_closed_app_gets_nothing(self):
        self.run_app()
        N._write("native-status.json", {"generation": "g1", "pid": 1, "time": time.time() - 60})
        self.assertFalse(N.update_supported())
        self.run_app()
        N._write("native-control.json", {"enabled": False, "generation": "g1"})
        self.assertIsNone(N.request_update(self.download_path, SHA, TAG))

    def test_reports_and_a_refused_request(self):
        self.assertEqual(N.update_report(), {})
        self.run_app()
        self.assertTrue(N.request_update(self.download_path, SHA, TAG))
        N._write(N.UPDATE_REQUEST, {**N._read(N.UPDATE_REQUEST), "path": "relative/" + NAME})
        self.assertIsNone(N.take_update_request("g1"))
        report = N.update_report()
        self.assertEqual((report["state"], report["generation"]), ("failed", "g1"))
        self.assertEqual(report["error"], N.UPDATE_REFUSED)
        self.assertTrue(N.request_update(self.download_path, SHA, TAG))
        self.assertEqual(N.update_report(), {}, "a new request must clear the last report")
        N.report_update("g1", "installing")
        self.assertEqual(N.update_report()["state"], "installing")
        with self.assertRaises(ValueError):
            N.report_update("g1", "done")

    def test_info_plist_version_matches_the_package_version(self):
        import plistlib
        root = Path(__file__).resolve().parents[1]
        with open(root / "__init__.py") as handle:
            version = handle.read().split("__version__", 1)[1].split("=", 1)[1].strip().strip("'\"")
        marketing = version.split("-", 1)[0]
        with open(root / "macos" / "AgentTelemetryMac" / "Resources" / "Info.plist", "rb") as handle:
            plist = plistlib.load(handle)
        self.assertEqual(plist["CFBundleShortVersionString"], marketing,
                         "Info.plist must carry the package marketing version (SelfUpdate requires it for the tag)")


class ReleaseTests(unittest.TestCase):
    def test_asset_names(self):
        self.assertEqual(UI.asset_name(TAG, "darwin", "arm64"), NAME)
        self.assertEqual(UI.asset_name(TAG, "darwin", "x86_64"), "AgentTelemetry-2.3.9-beta.1-macos-x86_64.dmg")
        self.assertEqual(UI.asset_name(TAG, "win32", "AMD64"), "AgentTelemetry-2.3.9-beta.1-windows-x64-setup.exe")
        self.assertIsNone(UI.asset_name(TAG, "win32", "ARM64"))
        self.assertIsNone(UI.asset_name(TAG, "linux", "x86_64"))

    def test_download_hosts(self):
        self.assertTrue(UI.download_url_ok(BASE + NAME))
        self.assertTrue(UI.download_url_ok("https://objects.githubusercontent.com/x?sig=1"))
        for url in ("http://github.com/x", "https://evil.example/x", "https://user:pw@github.com/x",
                    "https://github.com:8443/x", "https://github.com.evil.example/x", None, "https://[::1/"):
            self.assertFalse(UI.download_url_ok(url), url)

    def test_release_file_takes_only_the_published_release_assets(self):
        file, digest, sums = UI.release_file(release(), TAG, NAME)
        self.assertEqual((file["url"], file["size"], digest, sums), (BASE + NAME, len(PAYLOAD), SHA, BASE + "SHA256SUMS.txt"))
        no_digest = release()
        del no_digest["assets"][0]["digest"]
        self.assertIsNone(UI.release_file(no_digest, TAG, NAME)[1])
        moved = release()
        moved["assets"][0]["browser_download_url"] = "https://github.com/someone/else/releases/download/" + TAG + "/" + NAME
        no_sums = release()
        no_sums["assets"].pop()
        huge = release()
        huge["assets"][0]["size"] = UI.MAX_INSTALLER_BYTES + 1
        for bad in (release(draft=True), release(draft=None), release(tag_name="v2.3.8"), moved, no_sums, huge,
                    None, release(assets=None)):
            with self.assertRaises(UI.UpdateError):
                UI.release_file(bad, TAG, NAME)
        wrong = release()
        wrong["assets"][0]["digest"] = "sha256:xyz"
        with self.assertRaisesRegex(UI.UpdateError, "checksum"):
            UI.release_file(wrong, TAG, NAME)

    def test_checksums_file(self):
        self.assertEqual(UI.parse_sums(f"{SHA}  {NAME}\n{SHA} *other.exe\n\n".encode()), {NAME: SHA, "other.exe": SHA})
        for bad in (f"{SHA}  {NAME}\n{SHA}  {NAME}\n".encode(), b"nope  x\n", b"\xff\xfe", f"{SHA}  ../x\n".encode()):
            with self.assertRaises(UI.UpdateError):
                UI.parse_sums(bad)


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="telemetry-update-download-")
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / NAME

    def fetch(self, body, size=len(PAYLOAD), sha=SHA):
        class Opener:
            def open(self, request, timeout):
                return FakeResponse(body)
        with patch.object(UI, "_opener", return_value=Opener()):
            return UI.download(BASE + NAME, self.path, size, sha, lambda received: None)

    def test_keeps_only_a_file_of_the_right_size_and_sha(self):
        self.assertEqual(self.fetch(PAYLOAD), SHA)
        self.assertEqual(self.path.read_bytes(), PAYLOAD)
        self.path.unlink()
        for body, error in ((PAYLOAD[:-1], UI.INTERRUPTED), (PAYLOAD + b"x", UI.MISMATCH),
                            (PAYLOAD[:-1] + b"x", UI.MISMATCH)):
            with self.assertRaisesRegex(UI.UpdateError, error.split(".")[0]):
                self.fetch(body)
            self.assertFalse(self.path.exists())
            self.assertEqual(list(self.path.parent.iterdir()), [], "a partial download was left behind")

    def test_refuses_other_hosts_and_redirects_off_github(self):
        with self.assertRaises(UI.UpdateError):
            UI.download("https://evil.example/" + NAME, self.path, 1, SHA, lambda _: None)
        handler = UI._DownloadRedirects()
        request = UI.urllib.request.Request(BASE + NAME)
        self.assertIsNotNone(handler.redirect_request(request, None, 302, "Found", {},
                                                      "https://release-assets.githubusercontent.com/x"))
        with self.assertRaises(UI.urllib.error.HTTPError):
            handler.redirect_request(request, None, 302, "Found", {}, "https://evil.example/x")


class DownloadSizeTests(unittest.TestCase):
    """The size of a release file without GitHub's API: one byte of it is asked for, the length comes back."""

    def ask(self, *, status=206, headers=None, error=None):
        seen = []

        class Response(FakeResponse):
            pass

        class Opener:
            def open(self, request, timeout):
                seen.append(request)
                if error is not None:
                    raise error
                response = Response(b"x")
                response.status = status
                response.headers = headers or {}
                return response
        with patch.object(UI, "_opener", return_value=Opener()):
            try:
                return UI.download_size(BASE + NAME)
            finally:
                self.requests = seen

    def test_reads_the_length_from_a_range_answer(self):
        self.assertEqual(self.ask(headers={"Content-Range": "bytes 0-0/36225136"}), 36225136)
        self.assertEqual(self.requests[0].get_header("Range"), "bytes=0-0")
        self.assertEqual(self.ask(status=200, headers={"Content-Length": "4096"}), 4096)

    def test_refuses_what_it_cannot_trust(self):
        cases = (
            ({"status": 206, "headers": {"Content-Range": "bytes 0-0/*"}}, UI.NOT_FOR_THIS_COMPUTER),
            ({"status": 206, "headers": {"Content-Range": "bytes 0-9/100"}}, UI.NOT_FOR_THIS_COMPUTER),
            ({"status": 206, "headers": {"Content-Range": "bytes 0-0/0"}}, UI.NOT_FOR_THIS_COMPUTER),
            ({"status": 206, "headers": {"Content-Range": "bytes 0-0/%d" % (UI.MAX_INSTALLER_BYTES + 1)}},
             UI.NOT_FOR_THIS_COMPUTER),
            ({"status": 200, "headers": {"Content-Length": "-1"}}, UI.NOT_FOR_THIS_COMPUTER),
            ({"status": 204}, UI.NOT_FOR_THIS_COMPUTER),
            ({"error": UI.urllib.error.HTTPError(BASE + NAME, 404, "Not Found", {}, None)}, UI.NOT_FOR_THIS_COMPUTER),
            ({"error": UI.urllib.error.HTTPError(BASE + NAME, 302, "refused redirect", {}, None)}, UI.UNREACHABLE),
            ({"error": UI.urllib.error.URLError("offline")}, UI.UNREACHABLE),
        )
        for kwargs, reason in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(UI.UpdateError) as caught:
                self.ask(**kwargs)
            self.assertEqual(str(caught.exception), reason)
        with self.assertRaises(UI.UpdateError):
            UI.download_size("https://evil.example/" + NAME)

    def test_the_downloads_release_passes_the_same_checks_as_an_api_answer(self):
        value = UI.release_from_downloads(TAG, NAME, size_of=lambda url: 1234)
        file, digest, sums_url = UI.release_file(value, TAG, NAME)
        self.assertEqual(file, {"name": NAME, "size": 1234, "url": BASE + NAME})
        self.assertIsNone(digest)
        self.assertEqual(sums_url, BASE + "SHA256SUMS.txt")

    def test_only_the_apis_rate_limit_moves_to_the_downloads(self):
        for limited, kind in ((True, UI._Limited), (False, UI.UpdateError)):
            def refuse(url, limited=limited):
                raise UI.RN._APIError("x", limited=limited)
            with self.subTest(limited=limited), patch.object(UI.RN, "_fetch_json", side_effect=refuse), \
                    self.assertRaises(UI.UpdateError) as caught:
                UI.fetch_release(TAG)
            self.assertIs(type(caught.exception), kind)
            self.assertEqual(str(caught.exception), UI.UNREACHABLE)


class InstallerTests(Controls):
    def make(self, packaged=True, app_ready=True, lookup=None, sums=None, handover=True, name_for=None, fallback=None):
        self.handed, self.downloads, threads = [], [], []

        def download(url, path, size, sha, progress):
            self.downloads.append(url)
            progress(size // 2)
            path.write_bytes(PAYLOAD)
            return SHA

        def hand(path, sha, tag):
            self.handed.append((path, sha, tag))
            return handover

        installer = UI.UpdateInstaller(
            packaged=lambda: packaged, state_dir=self.root / "state",
            lookup=lookup or (lambda tag: release()),
            fallback=fallback or (lambda tag, name: self.fail("the downloads fallback is only for a refused API")),
            fetch=lambda url: sums if sums is not None else f"{SHA}  {NAME}\n".encode(),
            download=download, name_for=name_for or (lambda tag: UI.asset_name(tag, "darwin", "arm64")),
            handover=hand, app_ready=lambda: app_ready, report=N.update_report,
            start_thread=lambda target: threads.append(target))
        installer.run_threads = lambda: [threads.pop(0)() for _ in list(threads)]
        return installer

    def test_happy_path_downloads_the_offered_release_and_hands_it_over(self):
        installer = self.make()
        self.assertEqual(installer.snapshot()["state"], "idle")
        self.assertEqual(installer.start()["error"], UI.NOTHING_OFFERED)
        installer.offer("not a tag")
        self.assertEqual(installer.start()["error"], UI.NOTHING_OFFERED)
        installer.offer(TAG)
        started = installer.start()
        self.assertEqual((started["state"], started["version"], started["app"]), ("downloading", TAG, True))
        self.assertEqual(installer.start()["state"], "downloading", "a second press started another download")
        installer.run_threads()
        self.assertEqual(self.downloads, [BASE + NAME])
        path = self.root / "state" / UI.UPDATES_DIR / NAME
        self.assertEqual(self.handed, [(str(path), SHA, TAG)])
        self.assertEqual(installer.snapshot()["state"], "installing")
        # The app's own report of a failure, made after the hand-over, reaches the page.
        N.report_update("g1", "failed", "The downloaded update didn't check out, so nothing was changed.")
        failed = installer.snapshot()
        self.assertEqual((failed["state"], failed["error"]),
                         ("failed", "The downloaded update didn't check out, so nothing was changed."))
        # Pressing again reuses the verified file instead of downloading it again.
        installer.start()
        installer.run_threads()
        self.assertEqual(len(self.downloads), 1)
        self.assertEqual(len(self.handed), 2)

    def test_a_rate_limited_lookup_finds_the_files_at_their_download_addresses(self):
        def limited(tag):
            raise UI._Limited(UI.UNREACHABLE)
        asked = []

        def fallback(tag, name):
            asked.append((tag, name))
            return UI.release_from_downloads(tag, name, size_of=lambda url: len(PAYLOAD))
        installer = self.make(lookup=limited, fallback=fallback)
        self.run_app()
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertEqual(asked, [(TAG, NAME)])
        self.assertEqual(self.downloads, [BASE + NAME])
        self.assertEqual(installer.snapshot()["state"], "installing")

        # The checksum file still decides: a download address with no matching line keeps nothing.
        installer = self.make(lookup=limited, fallback=fallback, sums=b"")
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertEqual(installer.snapshot()["error"], UI.MISMATCH)

        # Any other lookup failure is the failure shown; the fallback isn't tried.
        def down(tag):
            raise UI.UpdateError(UI.UNREACHABLE)
        installer = self.make(lookup=down)
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertEqual(installer.snapshot()["error"], UI.UNREACHABLE)

    def test_a_request_no_app_takes_is_withdrawn(self):
        now = [1000.0]
        installer = self.make()
        installer._clock = lambda: now[0]
        installer._handover = N.request_update
        self.run_app()
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertEqual(installer.snapshot()["state"], "installing")
        now[0] += UI.TAKE_SECONDS + 1
        failed = installer.snapshot()
        self.assertEqual((failed["state"], failed["error"]), ("failed", UI.APP_GONE))
        self.assertFalse((N.support_dir() / N.UPDATE_REQUEST).exists(), "the stale request stayed for a later app")
        # Taken by the app (it reports installing): never withdrawn, however long the install takes.
        installer.start()
        installer.run_threads()
        self.assertIsNotNone(N.take_update_request("g1"))
        N.report_update("g1", "installing")
        now[0] += 3600
        self.assertEqual(installer.snapshot()["state"], "installing")

    def test_a_taken_request_with_no_report_fails_after_the_grace_period(self):
        now = [1000.0]
        installer = self.make()
        installer._clock = lambda: now[0]
        installer._handover = N.request_update
        self.run_app()
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertIsNotNone(N.take_update_request("g1"), "the app took the request but never reported")
        now[0] += UI.TAKEN_GRACE_SECONDS + 1
        # App gone: APP_GONE promptly after the grace period.
        installer._running = lambda: {"running": False}
        gone = installer.snapshot()
        self.assertEqual((gone["state"], gone["error"]), ("failed", UI.APP_GONE))
        # Still running but silent: several minutes, then APP_SILENT.
        installer.start()
        installer.run_threads()
        self.assertIsNotNone(N.take_update_request("g1"))
        installer._running = lambda: {"running": True}
        now[0] += UI.TAKEN_GRACE_SECONDS + 1
        self.assertEqual(installer.snapshot()["state"], "installing", "a running silent app still gets its minutes")
        now[0] += UI.TAKEN_SILENT_SECONDS
        silent = installer.snapshot()
        self.assertEqual((silent["state"], silent["error"]), ("failed", UI.APP_SILENT))

    def test_an_install_whose_app_never_comes_back_fails_instead_of_waiting_forever(self):
        now = [time.time()]
        installer = self.make()
        installer._clock = lambda: now[0]
        installer._handover = N.request_update
        self.run_app()
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertIsNotNone(N.take_update_request("g1"))
        N.report_update("g1", "installing")
        installer._running = lambda: {"running": True}
        now[0] = time.time() + UI.TAKEN_SILENT_SECONDS + 1
        self.assertEqual(installer.snapshot()["state"], "installing", "an app still open is still installing")
        # The app quit for the installer and nothing opened again for minutes: the installer failed.
        installer._running = lambda: {"running": False}
        stalled = installer.snapshot()
        self.assertEqual((stalled["state"], stalled["error"]), ("failed", UI.NOT_REOPENED))
        self.assertEqual(installer.start()["state"], "downloading", "a new attempt is allowed")

    def test_a_download_has_an_overall_deadline(self):
        clock = [0.0]

        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def read(self, n):
                clock[0] += UI.DOWNLOAD_DEADLINE_SECONDS / 3  # a host that drips, each read under the timeout
                return b"x"

        opener = type("Opener", (), {"open": lambda self, request, timeout: Response()})()
        target = self.root / "slow.dmg"
        with patch.object(UI, "_opener", lambda: opener), patch.object(UI.time, "monotonic", lambda: clock[0]):
            with self.assertRaises(UI.UpdateError):
                UI.download(BASE + NAME, target, 1000, None, lambda received: None)
        self.assertFalse(target.exists())
        self.assertFalse(target.with_name(target.name + ".part").exists(), "a stopped download keeps nothing")

    def test_the_deadline_holds_against_a_real_socket_that_drips(self):
        """One read must not wait for a whole chunk: a host sending a byte at a time stops at the deadline."""
        import http.server
        import socketserver
        import urllib.request
        stop = threading.Event()

        class Drip(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "100000")
                self.end_headers()
                try:
                    while not stop.is_set():
                        self.wfile.write(b"x")
                        self.wfile.flush()
                        time.sleep(0.02)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Drip)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(stop.set)
        url = f"http://127.0.0.1:{server.server_address[1]}/file"
        plain = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        opener = type("Opener", (), {"open": lambda self, request, timeout: plain.open(url, timeout=timeout)})()
        target = self.root / "drip.dmg"
        started = time.monotonic()
        with patch.object(UI, "_opener", lambda: opener), patch.object(UI, "DOWNLOAD_DEADLINE_SECONDS", 0.5):
            with self.assertRaises(UI.UpdateError):
                UI.download(BASE + NAME, target, 100000, None, lambda received: None)
        self.assertLess(time.monotonic() - started, 5, "stopped near the deadline, not after a full chunk")
        self.assertFalse(target.with_name(target.name + ".part").exists())

    def test_snapshot_does_not_overwrite_a_newer_state(self):
        installer = self.make()
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertEqual(installer.snapshot()["state"], "installing")
        # A newer download started meanwhile (state changed under the lock): snapshot must keep it.
        with installer._lock:
            installer._state = {"state": "downloading", "version": TAG, "progress": 0.5}
        installer._running = lambda: {"running": False}
        snap = installer.snapshot()
        self.assertEqual(snap["state"], "downloading")

    def test_an_old_report_does_not_fail_a_new_install(self):
        N.report_update("g1", "failed", "old")
        report = N._read(N.UPDATE_STATUS)
        N._write(N.UPDATE_STATUS, {**report, "time": time.time() - 3600})
        installer = self.make()
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertEqual(installer.snapshot()["state"], "installing")

    def test_refusals_are_static_reasons(self):
        cases = (
            (dict(packaged=False), UI.NOT_SUPPORTED),
            (dict(name_for=lambda tag: None), UI.NOT_SUPPORTED),
            (dict(app_ready=False), UI.NO_APP),
            (dict(sums=f"{'b' * 64}  {NAME}\n".encode()), UI.MISMATCH),
            (dict(sums=b"\n"), UI.MISMATCH),
            (dict(lookup=lambda tag: release(draft=True)), UI.NOT_FOR_THIS_COMPUTER),
            (dict(handover=False), UI.APP_GONE),
        )
        for options, error in cases:
            with self.subTest(options=options):
                installer = self.make(**options)
                installer.offer(TAG)
                installer.start()
                installer.run_threads()
                snapshot = installer.snapshot()
                self.assertEqual((snapshot["state"], snapshot["error"]), ("failed", error))

    def test_an_unexpected_error_never_reaches_the_page(self):
        def broken(tag):
            raise KeyError("/Users/someone/secret")
        installer = self.make(lookup=broken)
        installer.offer(TAG)
        installer.start()
        with patch.object(UI.sys, "stderr", io.StringIO()) as log:
            installer.run_threads()
        self.assertEqual(installer.snapshot()["error"], UI.FAILED)
        self.assertNotIn("secret", log.getvalue())

    def test_earlier_downloads_are_cleared(self):
        folder = self.root / "state" / UI.UPDATES_DIR
        folder.mkdir(parents=True)
        (folder / "AgentTelemetry-2.3.8-macos-arm64.dmg").write_bytes(b"old")
        (folder / (NAME + ".part")).write_bytes(b"partial")
        installer = self.make()
        installer.offer(TAG)
        installer.start()
        installer.run_threads()
        self.assertEqual(sorted(path.name for path in folder.iterdir()), [NAME])


class WindowsHalfTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="telemetry-update-windows-")
        self.addCleanup(temp.cleanup)
        self.updates = Path(temp.name) / "updates"
        self.updates.mkdir()
        self.name = WS.installer_name(TAG)
        (self.updates / self.name).write_bytes(PAYLOAD)

    def test_installer_is_checked_again(self):
        request = {"path": str(self.updates / self.name), "sha256": SHA, "tag": TAG}
        self.assertEqual(WS.installer_for(request, self.updates), (self.updates / self.name).resolve())
        for bad in ({**request, "sha256": "b" * 64}, {**request, "tag": "v2.3.9"},
                    {**request, "path": str(self.updates.parent / self.name)},
                    {**request, "path": str(self.updates / ".." / "updates" / ".." / self.name)}):
            with self.assertRaisesRegex(WS.UpdateFailed, "didn't check out"):
                WS.installer_for(bad, self.updates)
        (self.updates / self.name).unlink()
        with self.assertRaises(WS.UpdateFailed):
            WS.installer_for(request, self.updates)

    def test_installer_starts_detached_silent_and_relaunches(self):
        started = []
        WS.start_installer(self.updates / self.name, "C:\\log\\update-install.log",
                           popen=lambda command, **options: started.append((command, options)))
        command, options = started[0]
        self.assertEqual(command[0], str(self.updates / self.name))
        self.assertEqual(command[1:], ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/RELAUNCH=1",
                                       "/LOG=C:\\log\\update-install.log"])
        self.assertEqual(options["creationflags"], WS.DETACHED_PROCESS | WS.CREATE_NEW_PROCESS_GROUP)

        def refuse(*_, **__):
            raise OSError("blocked")
        with self.assertRaisesRegex(WS.UpdateFailed, "couldn't be started"):
            WS.start_installer(self.updates / self.name, "log", popen=refuse)

    def test_the_installer_is_hashed_again_right_before_it_starts(self):
        (self.updates / self.name).write_bytes(PAYLOAD)
        started = []
        popen = lambda command, **options: started.append(command)
        with self.assertRaises(WS.UpdateFailed):
            WS.start_installer(self.updates / self.name, "log", popen=popen, sha256="0" * 64)
        self.assertEqual(started, [], "a file that changed after the first check must never run")
        WS.start_installer(self.updates / self.name, "log", popen=popen, sha256=SHA)
        self.assertEqual(len(started), 1)

    def test_only_an_installed_copy_offers_it(self):
        root = self.updates.parent / "app"
        (root / "runtime").mkdir(parents=True)
        (root / "windows").mkdir()
        self.assertFalse(WS.supported(root))
        (root / "BUILD-INFO.json").write_text("{}")
        (root / "runtime" / "pythonw.exe").write_bytes(b"")
        (root / "windows" / "register_install.py").write_text("")
        with patch.object(WS.sys, "platform", "win32"):
            self.assertTrue(WS.supported(root))
        with patch.object(WS.sys, "platform", "darwin"):
            self.assertFalse(WS.supported(root))

    def test_installer_for_refuses_a_path_outside_updates_after_resolve(self):
        request = {"path": str(self.updates / self.name), "sha256": SHA, "tag": TAG}
        # A symlinked name inside updates that resolves outside it must be refused.
        outside = self.updates.parent / ("outside-" + self.name)
        outside.write_bytes(PAYLOAD)
        link = self.updates / self.name
        link.unlink()
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(WS.UpdateFailed, "didn't check out"):
            WS.installer_for(request, self.updates)
        link.unlink()
        # And a ".." escape that resolves outside is refused too.
        (self.updates / self.name).write_bytes(PAYLOAD)
        escape = {"path": str(self.updates / ".." / "updates" / ".." / self.name), "sha256": SHA, "tag": TAG}
        with self.assertRaises(WS.UpdateFailed):
            WS.installer_for(escape, self.updates)

    def test_tray_hooks_the_update_into_its_timer(self):
        source = (Path(__file__).resolve().parents[1] / "windows" / "tray.py").read_text(encoding="utf-8")
        timer = source[source.index("elif message == 0x113:"):source.index("elif message == 0x8002:")]
        self.assertIn("self.check_update()", timer)
        self.assertIn("ONE_CLICK_UPDATES = True", source)
        self.assertIn("native.announce_update_support(self.generation)", source)
        self.assertIn("post(self.window, 0x10, 0, 0)", source)

    def test_tray_resets_updating_on_every_path_and_refuses_a_second_start(self):
        source = (Path(__file__).resolve().parents[1] / "windows" / "tray.py").read_text(encoding="utf-8")
        install = source[source.index("    def install_update"):source.index("    def post_dashboard")]
        # Every terminal path resets; the success path keeps it set (check_update's wait reports instead).
        self.assertGreaterEqual(install.count("self.updating = False"), 2)
        self.assertIn("self.update_started = None", install)
        self.assertIn("resume_monitoring", source, "monitoring-on must persist across the update relaunch")
        check = source[source.index("    def check_update"):source.index("    def install_update")]
        self.assertIn("UPDATE_WAIT_SECONDS", check)
        self.assertIn("STILL_OPEN", check)
        self.assertIn("if self.updating:", check, "a second installer start must be impossible while updating")
        # The flag is used once: popped at launch, and dropped when the update fails or the tray stays open.
        self.assertIn('self.settings.pop("resume_monitoring", False)', source)
        self.assertGreaterEqual(install.count("self.forget_resume()"), 2)
        self.assertIn("self.forget_resume()", check)
        # An adopted dashboard is not stopped by the tray's quit: Setup must never run under it.
        self.assertIn("if self.monitor.process is None:", install)
        self.assertIn("updater.NOT_OWNED", install)
        self.assertIn('native._write("tray-settings.json", dict(self.settings))', source)


class RouteTests(Controls):
    def setUp(self):
        super().setUp()
        import dashboard as D
        self.D = D

    def test_check_offers_and_install_starts(self):
        D = self.D
        offered = []
        fake = type("Fake", (), {"offer": lambda self, tag: offered.append(tag),
                                 "snapshot": lambda self: {"state": "idle", "supported": True, "app": True},
                                 "start": lambda self: {"state": "downloading"}})()
        with patch.object(D, "UPDATER", fake):
            D._offer_from_check({"update_available": True, "latest": {"tag": "2.3.9"}})
            D._offer_from_check({"update_available": True, "latest": {"tag": TAG}})
            D._offer_from_check({"update_available": False, "latest": {"tag": TAG}})
            D._offer_from_check(None)
        self.assertEqual(offered, ["v2.3.9", TAG, None, None])

    def test_http(self):
        D = self.D
        server = D.ThreadingHTTPServer(("127.0.0.1", 0), D.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        import urllib.request
        fake = type("Fake", (), {"snapshot": lambda self: {"state": "idle"},
                                 "start": lambda self: {"state": "downloading", "version": TAG}})()

        def call(method, body=None, content_type="application/json"):
            request = urllib.request.Request(origin + "/api/update", method=method,
                                             data=None if body is None else json.dumps(body).encode(),
                                             headers={"Content-Type": content_type, "Origin": origin})
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    return response.status, json.loads(response.read())
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read() or b"{}")

        import urllib.error
        with patch.dict(D.BIND, {"host": "127.0.0.1", "port": server.server_port}), patch.object(D, "UPDATER", fake):
            self.assertEqual(call("GET"), (200, {"install": {"state": "idle"}}))
            self.assertEqual(call("POST", {"action": "install"}),
                             (200, {"install": {"state": "downloading", "version": TAG}}))
            self.assertEqual(call("POST", {"action": "install", "tag": "v9.9.9"})[0], 400,
                             "the page chose what to install")
            self.assertEqual(call("POST", {"action": "install"}, content_type="text/plain")[0], 403)
            with patch.object(D.Handler, "_loopback_client", lambda self: False):
                self.assertEqual(call("POST", {"action": "install"})[0], 403, "another machine started an update")


if __name__ == "__main__":
    unittest.main()
