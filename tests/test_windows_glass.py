import os
from pathlib import Path
import tempfile
import unittest

from windows.glass_window import (
    dashboard_origin, glass_available, navigation_action, process_failure_action, theme_message,
)
from windows.webview2 import find_runtime


ORIGIN = "http://127.0.0.1:7878"


class GlassWindowTests(unittest.TestCase):
    def test_runtime_checks_per_user_and_machine_in_install_order(self):
        with tempfile.TemporaryDirectory() as root:
            local = Path(root) / "local"
            program_files = Path(root) / "programs"
            env = {"LOCALAPPDATA": str(local), "ProgramFiles(x86)": str(program_files)}
            relative = Path("Microsoft/EdgeWebView/Application/123.0.4567.8/EBWebView/x64/EmbeddedBrowserWebView.dll")
            user_dll, machine_dll = local / relative, program_files / relative
            versions = {False: "123.0.4567.8", True: "123.0.4567.8"}
            installed = {user_dll, machine_dll}
            self.assertEqual(find_runtime(versions.get, env, installed.__contains__, "win-amd64"), user_dll)
            installed.remove(user_dll)
            self.assertEqual(find_runtime(versions.get, env, installed.__contains__, "win-amd64"), machine_dll)
            installed.clear()
            self.assertIsNone(find_runtime(versions.get, env, installed.__contains__, "win-amd64"))

    def test_runtime_rejects_invalid_registry_versions_and_unsupported_architecture(self):
        env = {"LOCALAPPDATA": os.path.abspath("fixture"), "ProgramFiles": os.path.abspath("machine")}
        for version in ("0.0.0", "..\\155.1.1.2", 155, None):
            with self.subTest(version=version):
                self.assertIsNone(find_runtime(lambda _: version, env, lambda _: True, "win-amd64"))
        self.assertIsNone(find_runtime(lambda _: "155.1.2.3", env, lambda _: True, "linux-amd64"))

    def test_only_supported_windows_with_transparency_get_glass(self):
        for build, transparency, contrast, expected in (
            (19045, 1, False, False), (22620, 1, False, False), (22621, 1, False, True),
            (26100, 0, False, False), (26100, 1, True, False),
        ):
            with self.subTest(build=build, transparency=transparency, contrast=contrast):
                self.assertEqual(glass_available(build, lambda *_: transparency, lambda: contrast), expected)

    def test_only_main_browser_and_renderer_exits_trigger_recovery(self):
        self.assertEqual(process_failure_action(0), "fallback")
        self.assertEqual(process_failure_action(1), "reload")
        for kind in (-1, *range(2, 10), 99):
            with self.subTest(kind=kind):
                self.assertIsNone(process_failure_action(kind))

    def test_a_page_that_crashes_again_soon_after_its_reload_falls_back(self):
        self.assertEqual(process_failure_action(1, since_reload=5.0), "fallback")
        self.assertEqual(process_failure_action(1, since_reload=120.0), "reload")
        self.assertEqual(process_failure_action(0, since_reload=120.0), "fallback")
        self.assertIsNone(process_failure_action(2, since_reload=5.0))

    def test_exact_loopback_origin_and_browser_handoff(self):
        self.assertEqual(dashboard_origin(ORIGIN + "/?range=7d#sessions"), ORIGIN)
        self.assertEqual(navigation_action(ORIGIN, ORIGIN + "/#sessions"), "allow")
        self.assertEqual(navigation_action(ORIGIN, "https://example.org/help"), "browser")
        self.assertEqual(navigation_action(ORIGIN, "http://127.0.0.1:8778/"), "browser")
        self.assertEqual(navigation_action(ORIGIN, ORIGIN, new_window=True), "browser")
        self.assertEqual(navigation_action(ORIGIN, "https://example.org/frame", main_frame=False), "cancel")
        for url in ("javascript:alert(1)", "data:text/html,<b>test</b>", "file:///example",
                    "http://127.0.0.1:7878@elsewhere.test", "http://127.0.0.1:7878\\@elsewhere.test",
                    "http://127.0.0.1:70000", "http://127.0.0.1:0", "http://[bad"):
            with self.subTest(url=url):
                self.assertEqual(navigation_action(ORIGIN, url), "cancel")
        self.assertIsNone(dashboard_origin("http://localhost:7878/"))
        self.assertIsNone(dashboard_origin("http://127.0.0.1.example.org:7878/"))

    def test_only_own_origin_can_set_a_supported_theme(self):
        for mode in ("auto", "light", "dark"):
            self.assertEqual(theme_message(ORIGIN, ORIGIN + "/?filter=true", mode), mode)
        for source in ("http://127.0.0.1:7879", "https://127.0.0.1:7878", "https://elsewhere.test",
                       "http://127.0.0.1:7878@elsewhere.test", None):
            self.assertIsNone(theme_message(ORIGIN, source, "dark"))
        for mode in ("Dark", "{'theme': 'dark'}", ["light"], "dark\n", None):
            self.assertIsNone(theme_message(ORIGIN, ORIGIN, mode))
