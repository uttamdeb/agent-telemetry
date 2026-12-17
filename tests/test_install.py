import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install
from windows.installer import register_install


class WindowsInstallerCloseTests(unittest.TestCase):
    def test_close_requests_the_native_quit_and_waits_for_the_heartbeat_to_clear(self):
        native = register_install.native
        with tempfile.TemporaryDirectory() as temporary:
            support = Path(temporary)
            with mock.patch.object(native, "support_dir", return_value=support):
                generation = "a" * 32
                native._write("native-install.json", {"entry": str(support / "windows" / "tray.py")})
                native._write("native-control.json", {"enabled": True, "generation": generation})
                native._write("native-status.json", {"generation": generation, "time": time.time()})

                def finish_save(interval):
                    self.assertEqual(interval, 0.5)
                    self.assertEqual(native._read("native-control.json"), {
                        "enabled": False, "generation": generation,
                    })
                    self.assertTrue(native.status()["running"])
                    native.unregister(generation)

                register_install.close_running_app(support, clock=lambda: 0.0, sleep=finish_save)
                self.assertFalse(native.status()["running"])

    def test_close_does_not_write_when_the_tray_is_already_closed(self):
        with mock.patch.object(register_install.native, "status", return_value={"running": False}), \
             mock.patch.object(register_install.native, "action") as action:
            register_install.close_running_app(Path.cwd())
        action.assert_not_called()

    def test_close_returns_a_failure_if_the_tray_never_finishes_saving(self):
        close = register_install.close_running_app
        times = iter((0.0, 0.0, 0.5, 1.0))
        sleep = mock.Mock()
        root = Path.cwd()
        native = register_install.native
        control = {"generation": "a" * 32, "enabled": True}
        records = {"native-install.json": {"entry": str(root / "windows" / "tray.py")},
                   "native-control.json": control, "native-status.json": {"generation": control["generation"]}}
        with mock.patch.object(native, "status", return_value={"running": True}), \
             mock.patch.object(native, "_read", side_effect=records.__getitem__), \
             mock.patch.object(native, "action",
                               side_effect=lambda enabled: control.update(enabled=enabled)) as action, \
             mock.patch.object(register_install.sys, "platform", "win32"), \
             mock.patch.object(register_install, "close_running_app",
                               side_effect=lambda app: close(app, timeout=1.0, clock=lambda: next(times), sleep=sleep)), \
             mock.patch("sys.stderr"):
            self.assertEqual(register_install.main(["close", "--app-root", str(root)]), 1)
        action.assert_called_once_with(False)
        self.assertEqual(sleep.call_args_list, [mock.call(0.5), mock.call(0.5)])

    def test_close_treats_a_tray_that_quit_meanwhile_as_closed(self):
        native = register_install.native
        root = Path.cwd()
        records = {"native-install.json": {"entry": str(root / "windows" / "tray.py")},
                   "native-control.json": {"generation": "a" * 32, "enabled": True}, "native-status.json": {}}
        with mock.patch.object(native, "status", side_effect=({"running": True}, {"running": False})), \
             mock.patch.object(native, "_read", side_effect=records.__getitem__), \
             mock.patch.object(native, "action") as action:
            register_install.close_running_app(root)
        action.assert_not_called()

    def test_close_refuses_a_running_tray_it_cannot_verify(self):
        native = register_install.native
        root = Path.cwd()
        records = {"native-install.json": {"entry": str(root / "windows" / "tray.py")},
                   "native-control.json": {"generation": "a" * 32, "enabled": True},
                   "native-status.json": {"generation": "b" * 32}}
        with mock.patch.object(native, "status", return_value={"running": True}), \
             mock.patch.object(native, "_read", side_effect=records.__getitem__), \
             mock.patch.object(native, "action") as action:
            with self.assertRaisesRegex(ValueError, "could not be verified"):
                register_install.close_running_app(root)
        action.assert_not_called()

    def test_close_leaves_a_different_installation_running(self):
        native = register_install.native
        root = Path.cwd()
        with mock.patch.object(native, "status", return_value={"running": True}), \
             mock.patch.object(native, "_read", return_value={"entry": str(root / "other" / "windows" / "tray.py")}), \
             mock.patch.object(native, "action") as action:
            with self.assertRaisesRegex(ValueError, "different AgentTelemetry installation"):
                register_install.close_running_app(root)
        action.assert_not_called()

    def test_setup_confirms_then_closes_then_holds_the_tray_mutex_until_install(self):
        script = (Path(install.__file__).parent / "windows" / "installer" / "AgentTelemetry.iss").read_text(encoding="utf-8")
        prepare = script.split("function PrepareToInstall", 1)[1].split("procedure CurStepChanged", 1)[0]
        ordered = (
            "RunGuard('check'", "if not WizardSilent()", "['Continue', 'Cancel']",
            "RunGuard('close'", "MutexDeadline := GetTickCount64() + 5000", "AcquireTrayMutex()", "RunGuard('check'",
        )
        previous = -1
        for phrase in ordered:
            previous = prepare.index(phrase, previous + 1)
        self.assertIn("postinstall nowait skipifsilent", script)
        postinstall = script.split("procedure CurStepChanged", 1)[1].split("procedure DeinitializeSetup", 1)[0]
        self.assertIn("ReleaseTrayMutex();", postinstall)

    def test_silent_relaunch_is_explicit_and_uses_the_installed_launcher(self):
        script = (Path(install.__file__).parent / "windows" / "installer" / "AgentTelemetry.iss").read_text(encoding="utf-8")
        relaunch = next(line for line in script.splitlines() if "Check: RelaunchRequested" in line)
        self.assertIn('register_install.py"" launch"', relaunch)
        self.assertIn("Flags: postinstall nowait runhidden;", relaunch)
        self.assertIn("WizardSilent() and (ExpandConstant('{param:RELAUNCH|0}') = '1')", script)


class WindowsPayloadTests(unittest.TestCase):
    def test_staged_dashboard_imports_all_allowlisted_backend_modules(self):
        with tempfile.TemporaryDirectory(prefix="agenttelemetry-payload-") as temporary:
            root = Path(temporary)
            payload = root / "payload"
            install.copy_windows_payload(payload)

            self.assertTrue((payload / "local_servers.py").is_file())
            self.assertTrue((payload / "local_servers_windows.py").is_file())
            source = (
                "import sys; from pathlib import Path; "
                f"sys.path.insert(0, {str(payload)!r}); "
                "import dashboard, local_servers, local_servers_windows; "
                "assert Path(dashboard.__file__).resolve().parent == Path(sys.path[0]).resolve(); "
                "assert Path(local_servers.__file__).resolve().parent == Path(sys.path[0]).resolve()"
            )
            environment = dict(os.environ)
            environment.update({
                "HOME": str(root),
                "LOCALAPPDATA": str(root / "LocalAppData"),
                "APPDATA": str(root / "AppData"),
                "XDG_DATA_HOME": str(root / "xdg-data"),
                "PYTHONDONTWRITEBYTECODE": "1",
            })
            subprocess.run(
                [sys.executable, "-I", "-c", source],
                cwd=str(root), env=environment, check=True, capture_output=True, text=True,
            )

            forbidden = {
                ".usage_cache.json", ".peers.json", ".peers", "server.log",
                ".local_servers.json", ".local_servers.json.lock",
                ".local_servers.json.lock.start.0123456789abcdefabcd",
            }
            self.assertFalse(any(path.name in forbidden for path in payload.rglob("*")))

    def test_private_local_server_inventory_and_locks_are_rejected(self):
        with tempfile.TemporaryDirectory(prefix="agenttelemetry-private-payload-") as temporary:
            payload = Path(temporary)
            for name in (
                ".local_servers.json",
                ".local_servers.json.lock",
                ".local_servers.json.lock.start.0123456789abcdefabcd",
                ".local_servers.fixture.tmp",
            ):
                with self.subTest(name=name):
                    marker = payload / name
                    marker.write_text("private", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "personal telemetry"):
                        install._validate_windows_payload(payload)
                    marker.unlink()

    def test_legacy_credentials_and_other_private_files_are_still_rejected(self):
        # 2.1.0 users may still have these files beside a checkout or payload.
        with tempfile.TemporaryDirectory(prefix="agenttelemetry-private-names-") as temporary:
            payload = Path(temporary)
            for name in (".usage_cache.json", ".peers.json", "mcp-access.json", "mcp-access.lock",
                         ".mcp-access-stage.tmp", "server.log", "project-names.json"):
                with self.subTest(name=name):
                    path = payload / name
                    path.write_text("private sentinel", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "personal telemetry"):
                        install._validate_windows_payload(payload)
                    path.unlink()

    def test_payload_has_no_optional_extension_modules(self):
        with tempfile.TemporaryDirectory(prefix="agenttelemetry-payload-names-") as temporary:
            payload = Path(temporary) / "payload"
            install.copy_windows_payload(payload)
            names = {path.name for path in payload.rglob("*") if path.is_file()}
            self.assertFalse({name for name in names if name.startswith(("mcp_", "telemetry_"))})
            self.assertNotIn("mcp.js", names)
            self.assertNotIn("insights.js", names)


if __name__ == "__main__":
    unittest.main()
