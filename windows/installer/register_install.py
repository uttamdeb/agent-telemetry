"""Register the binary install; usage history is never modified."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[2] if SCRIPT.parent.name == "installer" else SCRIPT.parents[1]
sys.path.insert(0, str(ROOT))
import native


def manifest():
    entry = ROOT / "windows" / "tray.py"
    pythonw = ROOT / "runtime" / "pythonw.exe"
    if not entry.is_file() or not pythonw.is_file():
        raise ValueError("The application or bundled Python is missing. Reinstall AgentTelemetry.")
    version = json.loads((ROOT / "BUILD-INFO.json").read_text(encoding="utf-8"))["version"]
    return {"platform": "win32", "entry": str(entry),
            "command": [str(pythonw), str(entry)], "version": version}


def update_login(previous, current):
    """Preserve an existing opt-in only when its command belongs to this app."""
    import winreg
    path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            value, _ = winreg.QueryValueEx(key, "AgentTelemetry")
            command = previous.get("command")
            if isinstance(command, list) and command and value == subprocess.list2cmdline(command):
                if current is None:
                    winreg.DeleteValue(key, "AgentTelemetry")
                else:
                    winreg.SetValueEx(key, "AgentTelemetry", 0, winreg.REG_SZ,
                                      subprocess.list2cmdline(current["command"]))
    except FileNotFoundError:
        pass


def close_running_app(app_root, *, timeout=300, clock=time.monotonic, sleep=time.sleep):
    """Ask the tray to save and quit through its normal native control. The wait covers the tray's own stop,
    which retries a slow ledger save for up to about four and a half minutes (Monitor.stop)."""
    if not native.status()["running"]:
        return
    entry = native._read("native-install.json").get("entry")
    target = app_root / "windows" / "tray.py"
    if not isinstance(entry, str) or not entry or Path(entry).resolve() != target.resolve():
        raise ValueError("The running tray belongs to a different AgentTelemetry installation.")
    generation = native._read("native-control.json").get("generation")
    if not generation or native._read("native-status.json").get("generation") != generation:
        # A tray that quit between the first check and these reads clears its status: it is closed, not unverified.
        if not native.status()["running"]:
            return
        raise ValueError("The running tray's native control could not be verified.")
    native.action(False)
    deadline = clock() + timeout
    while True:
        control = native._read("native-control.json")
        if control.get("generation") != generation or control.get("enabled") is not False:
            raise ValueError("The tray launch changed during setup. Quit the tray and try again.")
        if not native.status()["running"]:
            return
        remaining = deadline - clock()
        if remaining <= 0:
            raise ValueError("AgentTelemetry is still closing. Wait for its ledger save and try again.")
        sleep(min(0.5, remaining))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("check", "close", "register", "unregister", "launch"))
    parser.add_argument("--app-root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.operation == "check":
            return 10 if native.status()["running"] else 0
        if args.operation == "close":
            if sys.platform != "win32":
                raise ValueError("The Windows installer can only close the Windows tray.")
            if args.app_root is None or not args.app_root.is_absolute():
                raise ValueError("The setup application directory is required to close the tray.")
            close_running_app(args.app_root)
            return 0
        if args.operation == "launch":
            native.action(True)
            return 0
        if native.status()["running"]:
            raise ValueError("Quit AgentTelemetry and wait for its ledger save before updating or uninstalling.")
        previous = native._read("native-install.json")
        if args.operation == "register":
            current = manifest()
            update_login(previous, current)
            native._write("native-install.json", current)
        elif previous.get("entry") == str(ROOT / "windows" / "tray.py"):
            update_login(previous, None)
            native._write("native-install.json", {})
        return 0
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
