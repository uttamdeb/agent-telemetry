"""Exercise the real offline EXE with isolated settings and invented archived history."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def wait_for(predicate):
    for _ in range(100):
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError("Packaged tray lifecycle timed out.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--expected-cache-version", type=int, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="AgentTelemetry offline install ") as directory:
        root = Path(directory).resolve()
        app = root / "Application with spaces"
        local = root / "Local AppData"
        support = local / "AgentTelemetryNative"
        ledger = local / "AgentTelemetry" / ".usage_cache.json"
        ledger.parent.mkdir(parents=True)
        fixture = b'{"version":53,"files":{"invented":{"archived":true,"fixture":true}}}'
        ledger.write_bytes(fixture)
        environment = dict(os.environ, LOCALAPPDATA=str(local),
                           APPDATA=str(root / "Roaming"), PYTHONDONTWRITEBYTECODE="1")
        arguments = [str(args.installer.resolve()), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                     "/NORESTART", "/DIR=" + str(app)]

        def install(*flags):
            return subprocess.run([*arguments, *flags], env=environment, timeout=150)

        def heartbeat():
            status = support / "native-status.json"
            return json.loads(status.read_text(encoding="utf-8")) if status.exists() else {}

        assert install().returncode == 0, "Clean offline install failed."
        assert ledger.read_bytes() == fixture
        python = app / "runtime" / "python.exe"
        pythonw = app / "runtime" / "pythonw.exe"
        entry = app / "windows" / "tray.py"
        manifest = json.loads((support / "native-install.json").read_text())
        assert len(manifest["command"]) == 2
        assert Path(manifest["command"][0]).samefile(pythonw)
        assert Path(manifest["command"][1]).samefile(entry)
        assert manifest["version"] == args.expected_version
        info = json.loads((app / "BUILD-INFO.json").read_text())
        assert info["commit"] == args.expected_commit
        cache_probe = (
            "import ctypes, sqlite3, ssl, urllib.request, dashboard; "
            f"assert dashboard.CACHE_VERSION == {args.expected_cache_version}"
        )
        subprocess.run([str(python), "-c", cache_probe],
                       env=environment, check=True, timeout=30)
        # The backend the tray starts must report this build's own version, beta included, or the update check
        # treats a beta as the finished release. Tags before build_version() existed report the bare number.
        version_probe = (
            "import windows.monitor as m; "
            f"assert not hasattr(m, 'build_version') or m.build_version({str(app)!r}) == {args.expected_version!r}, "
            "getattr(m, 'build_version', str)(" + repr(str(app)) + ")"
        )
        subprocess.run([str(python), "-c", version_probe],
                       env=environment, check=True, timeout=30)
        subprocess.run([str(python), str(entry), "--self-test"],
                       env=environment, check=True, timeout=30)
        assert not (support / "tray-settings.json").exists(), "Install enabled a persistent startup option."
        assert install().returncode == 0, "Upgrade failed."
        assert not heartbeat(), "Silent setup launched the tray without /RELAUNCH=1."
        assert ledger.read_bytes() == fixture
        tray = subprocess.Popen([str(pythonw), str(entry)], env=environment)
        try:
            wait_for(lambda: heartbeat().get("pid") == tray.pid)
            assert install("/RELAUNCH=1").returncode == 0, "Installer failed to close the running tray gracefully."
            assert tray.wait(timeout=30) == 0, "The tray did not complete its normal quit."
            wait_for(lambda: heartbeat().get("pid") not in (None, tray.pid))
            assert install().returncode == 0, "Installer failed to close the relaunched tray gracefully."
            assert not heartbeat(), "Silent setup relaunched the tray without /RELAUNCH=1."
            assert ledger.read_bytes() == fixture
        finally:
            control = support / "native-control.json"
            if control.exists() and (tray.poll() is None or heartbeat()):
                value = json.loads(control.read_text())
                value["enabled"] = False
                temporary = support / "test-control.tmp"
                temporary.write_text(json.dumps(value))
                os.replace(temporary, control)
            tray.wait(timeout=30)
            wait_for(lambda: not heartbeat())
        subprocess.run([str(app / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                       env=environment, check=True, timeout=60)
        assert ledger.read_bytes() == fixture, "Uninstall changed usage history."
        assert not entry.exists()
        assert json.loads((support / "native-install.json").read_text()) == {}
        print("PASS offline EXE install, bundled runtime/Win32 UI, graceful upgrade, silent relaunch and ledger preservation.")


if __name__ == "__main__":
    main()
