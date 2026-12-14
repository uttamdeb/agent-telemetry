"""Private account metadata and account-wide quota snapshots. Stdlib only.

No credential decoding, background network lookup, or quota arithmetic from tokens.
The parser stores only allowlisted observations; peer exports exclude this module's
metadata. Live CLI queries run only after an explicit dashboard action.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import queue
import shlex
import shutil
import stat
import subprocess
import sys
import threading
import time

if __package__:
    from . import native as N
else:
    import native as N

STALE_AFTER = 300
# A forecast waits until a window has run long enough for its pace to mean something:
# ten minutes, or a twentieth of the window (15 min of a 5-hour one, about 8 h of a week).
FORECAST_MIN_SECONDS = 600
FORECAST_MIN_SHARE = 0.05
METADATA_VERSION = 1
_lock = threading.Lock()
_live = {}


class AccountChanged(ValueError):
    """A lookup cannot safely retain the previous account's figures."""


def text(value):
    if not isinstance(value, str) or not value or len(value) > 240:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        return None
    return value


def number(value, minimum=0, maximum=None):
    if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
        return None
    if value < minimum or (maximum is not None and value > maximum):
        return None
    return value


def timestamp(value):
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None: return None
            value = parsed.timestamp()
        except (ValueError, OverflowError): return None
    return number(value, 1, 253402300799)


def window(value, label, minutes=None, camel=False):
    if not isinstance(value, dict): return None
    used = number(value.get("usedPercent" if camel else "used_percent"), 0, 100)
    reset = timestamp(value.get("resetsAt" if camel else "resets_at"))
    duration = number(value.get("windowDurationMins" if camel else "window_minutes"), 1, 52560000)
    minutes = duration if duration is not None else minutes
    # An absent percentage means unavailable, never zero used / 100% remaining.
    return {"label": label, "used_percent": used,
            "remaining_percent": None if used is None else round(100 - used, 4),
            "resets_at": reset, "window_minutes": minutes}


def codex_snapshot(value, observed_at, camel=False):
    at = timestamp(observed_at)
    if not isinstance(value, dict) or at is None: return None
    windows = []
    for key in ("primary", "secondary"):
        w = window(value.get(key), key.title(), camel=camel)
        if w:
            mins = w["window_minutes"]
            w["label"] = "5-hour limit" if mins == 300 else "Weekly limit" if mins == 10080 else (
                f"{mins:g}-minute limit" if mins is not None else key.title() + " limit")
            windows.append(w)
    return {"observed_at": at, "limit_id": text(value.get("limitId" if camel else "limit_id")) or "codex",
            "limit_name": text(value.get("limitName" if camel else "limit_name")),
            "plan": text(value.get("planType" if camel else "plan_type")), "windows": windows}


def observe_codex(agg, kind, payload, at):
    metadata = agg.setdefault("account_metadata", {})
    if kind == "session_meta":
        for key in ("creator_account_id", "creator_user_id"):
            value = text(payload.get(key))
            if value: metadata[key] = value
    if kind == "event_msg" and payload.get("type") == "token_count":
        snapshot = codex_snapshot(payload.get("rate_limits"), at)
        if snapshot:
            snapshots = metadata.setdefault("quota_snapshots", {})
            key = snapshot["limit_id"]
            previous = snapshots.get(key)
            if previous is None or snapshot["observed_at"] >= previous["observed_at"]:
                if key in snapshots or len(snapshots) < 16: snapshots[key] = snapshot


def observe_claude(agg, record):
    value = text(record.get("accountUuid"))
    if value:
        ids = agg.setdefault("account_metadata", {}).setdefault("recorded_account_ids", [])
        if value not in ids and len(ids) < 16: ids.append(value)


def session_metadata(agg):
    m = agg.get("account_metadata") or {}
    # Deliberately omit quotas: they describe an account, not a session's usage.
    return {key: m[key] for key in ("creator_account_id", "creator_user_id", "recorded_account_ids") if key in m}


def _profile(source):
    return str(Path(os.environ.get("CODEX_HOME" if source == "codex" else "CLAUDE_CONFIG_DIR")
                    or Path.home() / (".codex" if source == "codex" else ".claude")).resolve())


def _auth_signature(source):
    # Only stat credential files. Never read/decode tokens, API keys or keychains.
    root = Path(_profile(source))
    paths = [root / "auth.json"] if source == "codex" else [root / ".credentials.json", root.with_suffix(".json")]
    signatures = []
    for path in paths:
        try:
            st = path.stat(); signatures.append((str(path), st.st_size, st.st_mtime_ns))
        except OSError: signatures.append((str(path), None, None))
    # Environment values are never included in a response or persisted.
    names = ("OPENAI_API_KEY", "CODEX_AUTH_TOKEN") if source == "codex" else (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")
    return (tuple(signatures), tuple(hashlib.sha256(os.environ.get(name, "").encode("utf-8")).digest() for name in names))


def _environment(source):
    environment = os.environ.copy()
    environment.pop("AGENT_TELEMETRY_CONTROL_TOKEN", None)
    if source == "codex": environment["CODEX_HOME"] = _profile(source)
    else:
        environment["CLAUDE_CONFIG_DIR"] = _profile(source)
        environment["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    return environment


def _codex_read():
    executable = N.codex_executable()
    if not executable: raise ValueError("Codex's command-line program wasn't found on this device.")
    # This child exposes only read methods. Never start/resume a thread/model turn.
    process = subprocess.Popen([executable, "app-server", "--listen", "stdio://", "-c", "analytics.enabled=false"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", env=_environment("codex"),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    replies = queue.Queue()
    def reader():
        try:
            for line in process.stdout:
                try: message = json.loads(line)
                except ValueError: continue
                if isinstance(message, dict) and type(message.get("id")) is int:
                    replies.put(message)
        finally:
            # The reader owns this stream. Closing it on another thread can block
            # forever on a read lock when a CLI descendant inherits its pipe.
            process.stdout.close()
            replies.put(None)
    threading.Thread(target=reader, daemon=True).start()
    deadline = time.monotonic() + 25
    def request(identifier, method, params):
        process.stdin.write(json.dumps({"id": identifier, "method": method, "params": params}) + "\n")
        process.stdin.flush()
        while True:
            try: message = replies.get(timeout=max(.01, deadline - time.monotonic()))
            except queue.Empty: raise ValueError("Codex account lookup timed out; retry or update its CLI.")
            if message is None: raise ValueError("This Codex installation does not expose the account API.")
            if message.get("id") != identifier: continue
            if "error" in message: raise ValueError("Codex could not read account limits. Check sign-in or update its CLI.")
            result = message.get("result")
            if not isinstance(result, dict): raise ValueError("Codex returned an unsupported account response.")
            return result
    try:
        request(1, "initialize", {"clientInfo": {"name": "agent_telemetry", "title": "AgentTelemetry", "version": "2.3.14"}})
        process.stdin.write('{"method":"initialized","params":{}}\n'); process.stdin.flush()
        before = request(2, "account/read", {"refreshToken": False}).get("account")
        limits = request(3, "account/rateLimits/read", {}) if isinstance(before, dict) and before.get("type") == "chatgpt" else {}
        after = request(4, "account/read", {"refreshToken": False}).get("account")
        if before != after: raise AccountChanged("Codex account changed during lookup; discard and retry.")
        return before, limits
    except (OSError, BrokenPipeError):
        raise ValueError("Codex account connection failed; retry or update its CLI.") from None
    finally:
        process.stdin.close()
        try: process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.terminate()  # only our metadata child, never the user's Codex
            try: process.wait(timeout=3)
            except subprocess.TimeoutExpired: pass


def _claude_read():
    executable = shutil.which("claude")
    if not executable: raise ValueError("Claude Code CLI is unavailable on the dashboard's PATH.")
    try:
        result = subprocess.run([executable, "auth", "status"], capture_output=True,
            text=True, encoding="utf-8", timeout=20, env=_environment("claude"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        raise ValueError("Claude auth status is unavailable; check sign-in or update its CLI.") from None
    if result.returncode not in (0, 1) or not isinstance(data, dict) or type(data.get("loggedIn")) is not bool:
        raise ValueError("Claude returned an unsupported auth status response.")
    return data


def refresh_account(source, confirmed=False):
    if source not in ("codex", "claude"): raise ValueError("Unsupported account source.")
    if confirmed is not True: raise ValueError("Explicit consent is required for a CLI account lookup that may contact the provider.")
    with _lock:
        signature = _auth_signature(source)
        try:
            if source == "codex":
                account, limits = _codex_read()
                account = account if isinstance(account, dict) else {}
                identity = {"auth": text(account.get("type")) or "signed out / unavailable",
                            "email": text(account.get("email")), "plan": text(account.get("planType")),
                            "credential_source": text(account.get("credentialSource"))}
                buckets = limits.get("rateLimitsByLimitId")
                values = list(buckets.values())[:16] if isinstance(buckets, dict) and buckets else [limits.get("rateLimits")]
                snapshots = [s for s in (codex_snapshot(v, time.time(), camel=True) for v in values) if s]
            else:
                account = _claude_read()
                identity = {"auth": text(account.get("authMethod")) if account["loggedIn"] else "signed out",
                            "email": text(account.get("email")), "plan": text(account.get("subscriptionType")),
                            "provider": text(account.get("apiProvider")), "organization_id": text(account.get("orgId"))}
                snapshots = []
            if signature != _auth_signature(source):
                raise AccountChanged("Account files changed during lookup; discard and retry.")
            _live[source] = {"identity": identity, "snapshots": snapshots,
                             "observed_at": time.time(), "signature": signature, "error": None}
        except AccountChanged:
            _live.pop(source, None)
            raise
        except ValueError as error:
            old = _live.get(source)
            if old and old["signature"] == signature: old["error"] = str(error)
            else: _live.pop(source, None)
            raise


def forecast(w, observed_at):
    """When a window's limit would run out if use kept the pace it has had since the window began.

    A window begins `window_minutes` before its reset. Codex logs show it: a 5-hour window read 0% used at
    11:49:39 with its reset at 16:49:31, and the reset stayed put while use climbed. The pace is the share
    used so far over the time since the window began, so one reading is enough and nothing is stored.
    It is an estimate, never a provider figure; the dashboard labels it so.

    None: no forecast (unknown fields, too early, already used up, or the reading is past its reset).
    Otherwise {"since": window start, "runs_out_at": time, or None when it lasts until the reset}.
    """
    used, reset, minutes = w.get("used_percent"), w.get("resets_at"), w.get("window_minutes")
    if used is None or reset is None or not minutes or used >= 100 or observed_at >= reset: return None
    start = reset - minutes * 60
    elapsed = observed_at - start
    if elapsed < max(FORECAST_MIN_SECONDS, minutes * 60 * FORECAST_MIN_SHARE): return None
    runs_out = start + elapsed * 100.0 / used if used > 0 else math.inf
    return {"since": start, "runs_out_at": runs_out if runs_out < reset else None}


def _present(snapshot, now, force_stale=False):
    result = dict(snapshot)
    age = now - snapshot["observed_at"]
    result["stale"] = force_stale or age < 0 or age > STALE_AFTER
    windows = []
    for w in snapshot["windows"]:
        expired = w["resets_at"] is not None and now >= w["resets_at"]
        windows.append(dict(w, stale=result["stale"] or w["resets_at"] is None or expired, expired=expired,
                            forecast=None if expired or age < 0 else forecast(w, snapshot["observed_at"])))
    result["windows"] = windows
    return result


def build_accounts(aggregates, device, now=None):
    now = time.time() if now is None else now
    # Different profiles and metered buckets stay separate. Never sum percentages.
    observed = {}
    for agg in aggregates:
        if agg.get("_device") and agg["_device"] != device: continue
        if agg.get("source") != "codex": continue
        # Ledger paths can come from another OS. Inspect components without
        # interpreting a copied Windows path as one filename on macOS/Linux.
        path = PurePosixPath(str(agg.get("path", "")).replace("\\", "/"))
        root = next((p.parent for p in path.parents if p.name in ("sessions", "archived_sessions")), None)
        profile = str(root) if root else "unresolved profile"
        for key, snapshot in (agg.get("account_metadata", {}).get("quota_snapshots") or {}).items():
            slot = (profile, key)
            if slot not in observed or snapshot["observed_at"] > observed[slot]["observed_at"]:
                observed[slot] = snapshot
    entries = []
    with _lock:
        for source in ("codex", "claude"):
            entry = {"source": source, "device": device, "profile": _profile(source), "identity": None,
                     "identity_stale": True, "snapshots": [], "error": None}
            live = _live.get(source)
            if live and live["signature"] == _auth_signature(source):
                entry.update(identity=live["identity"], observed_at=live["observed_at"],
                             identity_stale=not 0 <= now - live["observed_at"] <= STALE_AFTER or bool(live["error"]),
                             error=live["error"])
                entry["snapshots"] = [dict(_present(s, now, bool(live["error"])), origin="Codex account API",
                    attribution="Account reported by this CLI lookup; other running processes may use different auth.") for s in live["snapshots"]]
            elif live:
                entry["error"] = "Sign-in metadata changed. Refresh account details; previous account limits hidden."
            if source == "claude":
                try:
                    capture = json.loads((N.support_dir() / "claude-quota-snapshot.json").read_text(encoding="utf-8"))
                    captured = claude_snapshot(capture.get("rate_limits"), capture.get("observed_at"))
                    if captured: entry["snapshots"].append(dict(_present(captured, now), origin="Claude status-line capture",
                        attribution="Account identity is not included in the status-line payload; cannot match this to the displayed sign-in."))
                except FileNotFoundError: pass
                except (OSError, ValueError, AttributeError, TypeError):
                    entry["error"] = "Claude status-line capture is unreadable; no quota inferred."
            entry["unavailable"] = ("Refresh account details to read this CLI's auth and plan." if not entry["identity"] else
                "Subscription quotas are unavailable for API-key or other non-ChatGPT auth." if source == "codex" and entry["identity"]["auth"] != "chatgpt" else
                "No quota snapshot returned." if source == "codex" else
                "Claude auth status has no quota percentages. Configure the optional local status-line capture.")
            entries.append(entry)
    # Offline log observations are intentionally separate from current sign-in.
    for (profile, _), snapshot in sorted(observed.items()):
        entries.append({"source": "codex", "device": device, "profile": profile, "identity": None,
            "snapshots": [dict(_present(snapshot, now), origin="Local Codex log",
                attribution="Account-wide observation; billing account is not recorded with this snapshot. It may belong to a previous sign-in.")],
            "unavailable": "Historical log observation; current account/auth unavailable.", "identity_stale": True})
    return {"entries": entries, "stale_after_seconds": STALE_AFTER, "device": device}


def claude_snapshot(value, observed_at):
    if not isinstance(value, dict) or timestamp(observed_at) is None: return None
    windows = []
    for key, label, mins in (("five_hour", "5-hour limit", 300), ("seven_day", "Weekly limit", 10080)):
        raw = value.get(key)
        if isinstance(raw, dict):
            w = window({"used_percent": raw.get("used_percentage"), "resets_at": raw.get("resets_at")}, label, mins)
            windows.append(w)
    return {"observed_at": timestamp(observed_at), "limit_id": "claude", "plan": None, "windows": windows}


def capture_claude(data):
    if not isinstance(data, dict): raise ValueError("Expected a Claude status-line JSON object.")
    snapshot = claude_snapshot(data.get("rate_limits"), time.time())
    # Store exactly the two documented subscriber windows, never prompts, paths,
    # spend-limit gateway data, credentials or context-window percentages.
    rate = {}
    for w in (snapshot or {}).get("windows", []):
        key = "five_hour" if w["window_minutes"] == 300 else "seven_day"
        rate[key] = {"used_percentage": w["used_percent"], "resets_at": w["resets_at"]}
    # An API-key / missing-windows payload replaces the old snapshot, not retains it.
    N._write("claude-quota-snapshot.json", {"observed_at": time.time(), "rate_limits": rate})


# ---------- Connect Claude's status line ----------
# Only after the user confirms in the dashboard does AgentTelemetry set `statusLine` in
# Claude Code's user settings. The command runs a small script kept in this app's own
# folder (so app updates and moves don't break it) that saves the two documented limit
# windows, then shows the user's previous status line, or the limits.
STATUSLINE_SCRIPT = "claude-statusline.py"
STATUSLINE_STATE = "claude-statusline.json"
SETTINGS_LIMIT = 4 * 1024 * 1024
STATUSLINE_SOURCE = r'''# AgentTelemetry's Claude Code status line. It saves the 5-hour and weekly limit
# readings Claude Code passes to status lines (only those two), so the AgentTelemetry
# dashboard can show them, then shows your previous status line, or the limits.
# Disconnect it from the dashboard (Cost, Claude Code limits). AgentTelemetry
# rewrites this file, so edits here are lost.
import json, math, os, shutil, subprocess, sys, time, uuid

HERE = os.path.dirname(os.path.abspath(__file__))


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        return None
    return value


def save(payload):
    limits = payload.get("rate_limits")
    rate = {}
    for key in ("five_hour", "seven_day"):
        window = limits.get(key) if isinstance(limits, dict) else None
        if isinstance(window, dict):
            rate[key] = {"used_percentage": number(window.get("used_percentage"), 0, 100),
                         "resets_at": number(window.get("resets_at"), 1, 253402300799)}
    # Like `accounts.py --capture-claude`: the latest reading wins, even one without limits.
    target = os.path.join(HERE, "claude-quota-snapshot.json")
    temporary = target + "." + uuid.uuid4().hex + ".tmp"
    try:
        with open(temporary, "x", encoding="utf-8") as file:
            if os.name != "nt":
                os.chmod(temporary, 0o600)
            json.dump({"observed_at": time.time(), "rate_limits": rate}, file)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return rate


def previous():
    try:
        with open(os.path.join(HERE, "claude-statusline.json"), encoding="utf-8") as file:
            command = (json.load(file).get("previous") or {}).get("command")
    except (OSError, ValueError, AttributeError):
        return None
    return command if isinstance(command, str) and command.strip() else None


def shell(command):
    # Run it the way Claude Code would have: a POSIX shell, or on Windows Git Bash
    # when it is installed and PowerShell otherwise.
    if os.name != "nt":
        login = os.environ.get("SHELL") or ""
        usable = os.path.basename(login) in ("bash", "zsh", "sh", "dash", "ksh") and os.access(login, os.X_OK)
        return [login if usable else "/bin/sh", "-c", command]
    bash = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH") or ""
    git = shutil.which("git")
    if not os.path.isfile(bash) and git:
        # Git for Windows puts git.exe in bin, cmd or mingw64\bin; bash.exe is in its bin.
        folder = os.path.dirname(os.path.abspath(git))
        for root in (folder, os.path.dirname(folder), os.path.dirname(os.path.dirname(folder))):
            candidate = os.path.join(root, "bash.exe") if root == folder else os.path.join(root, "bin", "bash.exe")
            if os.path.isfile(candidate):
                bash = candidate
                break
    if os.path.isfile(bash):
        return [bash, "-c", command]
    return ["powershell.exe", "-NoProfile", "-Command", command]


def main():
    raw = sys.stdin.buffer.read()
    rate = None
    try:
        payload = json.loads(raw.decode("utf-8")) if len(raw) <= 1 << 20 else None
        if isinstance(payload, dict):
            rate = save(payload)
    except (OSError, ValueError) as error:
        sys.stderr.write("AgentTelemetry couldn't save Claude's limits: " + type(error).__name__ + "\n")
    command = previous()
    if command:
        try:
            done = subprocess.run(shell(command), input=raw, stdout=subprocess.PIPE, timeout=60)
        except (OSError, subprocess.SubprocessError) as error:
            sys.stderr.write("AgentTelemetry couldn't run your previous status line: " + type(error).__name__ + "\n")
            return 1
        sys.stdout.buffer.write(done.stdout)
        sys.stdout.flush()
        return done.returncode
    parts = []
    for key, label in (("five_hour", "5-hour limit"), ("seven_day", "Weekly limit")):
        used = ((rate or {}).get(key) or {}).get("used_percentage")
        if used is not None:
            parts.append(label + ": " + format(round(100 - used, 1), "g") + "% left")
    # Nothing to show (before the first reply, or a sign-in without plan limits): stay
    # blank, as Claude Code was without a status line.
    if parts:
        sys.stdout.buffer.write(" · ".join(parts).encode("utf-8") + b"\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def _claude_settings():
    return Path(_profile("claude")) / "settings.json"


def _statusline_python():
    """The interpreter running this dashboard, with a console, by a path that survives upgrades."""
    python = Path(sys.executable or "")
    if not python.is_file():
        raise ValueError("Couldn't find the Python that runs AgentTelemetry.")
    if os.name == "nt" and python.name.lower() == "pythonw.exe" and (python.parent / "python.exe").is_file():
        python = python.parent / "python.exe"   # pythonw has no stdout for Claude to read
    # Homebrew-style versioned paths vanish on upgrade; prefer the PATH name for the same file.
    alias = shutil.which("python3") if os.name != "nt" else None
    if alias and Path(alias).is_absolute() and os.path.realpath(alias) == os.path.realpath(python):
        python = Path(alias)
    return python


def _windows_arg(path):
    # Claude Code runs status lines through Git Bash or PowerShell on Windows. One unquoted
    # forward-slash path runs in both, so a folder name with a space takes its short 8.3
    # name; every other part stays as it is.
    parts = list(PureWindowsPath(path).parts)
    for index in range(1, len(parts)):
        if " " not in parts[index]: continue
        import ctypes
        full = str(PureWindowsPath(*parts[:index + 1]))
        size = ctypes.windll.kernel32.GetShortPathNameW(full, None, 0)
        buffer = ctypes.create_unicode_buffer(size or 1)
        if size and ctypes.windll.kernel32.GetShortPathNameW(full, buffer, size):
            parts[index] = PureWindowsPath(buffer.value).name
    value = str(PureWindowsPath(*parts)).replace("\\", "/")
    if not value or not all(c.isalnum() or c in "_./:~-" for c in value):
        raise ValueError("Claude can't run a status line from this path on Windows (a space or symbol "
                         "without a short name): " + str(path))
    return value


def _statusline_command(python, script):
    if os.name == "nt":
        return " ".join(_windows_arg(p) for p in (python, script))
    return " ".join(shlex.quote(str(p)) for p in (python, script))


def _settings_read():
    """(bytes or None, parsed object or None, problem or None) for Claude's user settings."""
    path = _claude_settings()
    try:
        with open(path, "rb") as file:
            raw = file.read(SETTINGS_LIMIT + 1)
    except FileNotFoundError:
        return None, {}, None
    except OSError as error:
        return None, None, "Couldn't read Claude's settings file (" + type(error).__name__ + ")."
    if len(raw) > SETTINGS_LIMIT:
        return raw, None, "Claude's settings file is too large to edit safely."
    try:
        value = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        return raw, None, "Claude's settings file isn't valid JSON. Fix it in Claude Code first."
    if not isinstance(value, dict):
        return raw, None, "Claude's settings file isn't a JSON object. Fix it in Claude Code first."
    return raw, value, None


def _signature(raw):
    return hashlib.sha256(raw).hexdigest() if raw is not None else "absent"


def _ours(status_line):
    # Whichever AgentTelemetry app connected it (free or Pro, any Python), the command
    # ends with the script in the shared app folder.
    command = status_line.get("command") if isinstance(status_line, dict) else None
    return isinstance(command, str) and (N.support_dir().name + "/" + STATUSLINE_SCRIPT) in command.replace("\\", "/")


def _write_script():
    root = N.support_dir()
    script = root / STATUSLINE_SCRIPT
    try:
        if script.read_text(encoding="utf-8") == STATUSLINE_SOURCE: return script
    except (OSError, ValueError): pass
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = root / (STATUSLINE_SCRIPT + "." + os.urandom(8).hex() + ".tmp")
    try:
        with open(temporary, "x", encoding="utf-8", newline="\n") as file:
            if os.name != "nt": os.chmod(temporary, 0o600)
            file.write(STATUSLINE_SOURCE)
        os.replace(str(temporary), str(script))
    finally:
        try: temporary.unlink()
        except FileNotFoundError: pass
    return script


def statusline_status(detail=False):
    """Whether AgentTelemetry's status line is set in Claude's user settings.

    `detail` adds the settings path, the current and planned commands and a signature
    the change must match; only this machine's own dashboard asks for it.
    """
    raw, settings, problem = _settings_read()
    current = settings.get("statusLine") if isinstance(settings, dict) else None
    state = "unreadable" if problem else "connected" if _ours(current) else "off"
    result = {"state": state, "error": problem}
    if state == "connected":
        saved = N._read(STATUSLINE_STATE)
        python = saved.get("python")
        if isinstance(python, str) and not Path(python).is_file():
            result.update(state="broken", error="Claude's status line points to a Python that no longer exists. Reconnect to fix it.")
        else:
            try: _write_script()   # keep our own script current after an app update
            except OSError as error:
                sys.stderr.write("[accounts] couldn't refresh the Claude status-line script: " + type(error).__name__ + "\n")
        try:
            capture = json.loads((N.support_dir() / "claude-quota-snapshot.json").read_text(encoding="utf-8"))
            reading = claude_snapshot(capture.get("rate_limits"), capture.get("observed_at"))
            if reading:
                result["reading"] = {"observed_at": reading["observed_at"],
                                     "limits": sum(w["used_percent"] is not None for w in reading["windows"])}
        except FileNotFoundError: pass
        except (OSError, ValueError, AttributeError, TypeError) as error:
            sys.stderr.write("[accounts] couldn't read the Claude status-line reading: " + type(error).__name__ + "\n")
    if detail:
        result.update(settings_path=str(_claude_settings()), signature=_signature(raw),
                      folder_exists=_claude_settings().parent.is_dir())
        previous = N._read(STATUSLINE_STATE).get("previous") if state in ("connected", "broken") else current
        command = previous.get("command") if isinstance(previous, dict) else None
        result["previous_command"] = command if isinstance(command, str) and command.strip() else None
        try:
            # Windows short names exist only for folders that exist, so make the app's own first.
            N.support_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
            result["command"] = _statusline_command(_statusline_python(), N.support_dir() / STATUSLINE_SCRIPT)
        except (OSError, ValueError) as error:
            result.update(command=None, error=result["error"] or str(error))
    return result


def _settings_write(settings, raw):
    path = _claude_settings()
    target = path.resolve() if path.is_symlink() else path   # keep a dotfiles symlink in place
    text = raw.decode("utf-8-sig") if raw is not None else ""
    line = next((l for l in text.splitlines()[1:] if l.strip()), "")
    indent = line[:len(line) - len(line.lstrip())] or "  "
    body = json.dumps(settings, indent=indent, ensure_ascii=False)
    if raw is None or text.endswith("\n"): body += "\n"
    temporary = target.parent / ("." + target.name + "." + os.urandom(8).hex() + ".tmp")
    try:
        with open(temporary, "x", encoding="utf-8", newline="") as file:
            try: os.chmod(temporary, stat.S_IMODE(target.stat().st_mode))
            except FileNotFoundError:
                if os.name != "nt": os.chmod(temporary, 0o600)
            file.write(body)
        os.replace(str(temporary), str(target))
    finally:
        try: temporary.unlink()
        except FileNotFoundError: pass


def change_statusline(action, signature, confirmed):
    """Connect or disconnect AgentTelemetry's Claude status line; the user confirmed it."""
    if confirmed is not True:
        raise ValueError("Changing Claude's status line needs your confirmation.")
    if action not in ("connect", "disconnect"):
        raise ValueError("Unknown status-line action.")
    with _lock:
        raw, settings, problem = _settings_read()
        if problem: raise ValueError(problem)
        if not isinstance(signature, str) or signature != _signature(raw):
            raise ValueError("Claude's settings changed since you opened this. Nothing was changed; try again.")
        current = settings.get("statusLine")
        if action == "connect":
            if not _claude_settings().parent.is_dir():
                raise ValueError("Claude Code's settings folder wasn't found. Open Claude Code once, then try again.")
            saved = N._read(STATUSLINE_STATE)
            previous = saved.get("previous") if _ours(current) else current
            python = _statusline_python()
            script = _write_script()
            command = _statusline_command(python, script)
            N._write(STATUSLINE_STATE, {"previous": previous, "python": str(python), "command": command})
            updated = dict(previous) if isinstance(previous, dict) else {}
            updated.update(type="command", command=command)
            settings["statusLine"] = updated
        else:
            if not _ours(current):
                raise ValueError("Claude's status line isn't AgentTelemetry's any more, so it was left as it is.")
            previous = N._read(STATUSLINE_STATE).get("previous")
            if previous is None: settings.pop("statusLine", None)
            else: settings["statusLine"] = previous
        try:
            _settings_write(settings, raw)
        except OSError as error:
            raise ValueError("Couldn't save Claude's settings (" + (error.strerror or type(error).__name__) + "). Nothing was changed.") from error
        if action == "disconnect":
            for name in (STATUSLINE_STATE, STATUSLINE_SCRIPT, "claude-quota-snapshot.json"):
                try: (N.support_dir() / name).unlink()
                except FileNotFoundError: pass
    return statusline_status(detail=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Capture only Claude's documented quota fields from status-line stdin.")
    cli.add_argument("--capture-claude", action="store_true", required=True)
    cli.parse_args()
    try:
        data = json.loads(sys.stdin.read(1024 * 1024))
        capture_claude(data)
        # Usable as a standalone status line; wrappers can discard our output.
        snapshot = claude_snapshot(data.get("rate_limits"), time.time())
        parts = [f"{w['label']}: {100 - w['used_percent']:g}% left" for w in (snapshot or {}).get("windows", [])
                 if w["used_percent"] is not None]
        print(" · ".join(parts) or "AgentTelemetry: subscription limits unavailable")
    except (OSError, ValueError) as error:
        sys.stderr.write("AgentTelemetry quota capture failed: " + type(error).__name__ + "\n")
        sys.exit(1)
