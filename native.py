"""Local native-app installation/control. No network, no telemetry contents."""
import json
import ntpath
import os
from pathlib import Path
import platform
import posixpath
import re
import subprocess
import sys
import threading
import time
import uuid

_lock = threading.Lock()
REFRESH_INTERVALS = (0, 15, 60, 300, 900)
_CODEX_FOUND = {"at": None, "path": None}
_CODEX_TTL = 60
_EDITOR_DIR = re.compile(r"\.(vscode|cursor|windsurf|antigravity)")
_CODEX_EXTENSION = re.compile(r"openai\.chatgpt-(\d+(?:\.\d+)*)")


_STORE_PACKAGES = (r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion"
                   r"\AppModel\Repository\Packages")
_STORE_NAME = re.compile(r"OpenAI\.Codex_(\d+(?:\.\d+){1,3})_(x64|x86|arm64|neutral)__([a-z0-9]+)", re.IGNORECASE)
_NPM_LAUNCHER = re.compile(r"[\\/]@openai[\\/]codex[\\/]bin[\\/]codex\.js$")


def _version_key(text):
    match = re.match(r"v?(\d+(?:\.\d+)*)", text)
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def _store_codex_root(arm=False):
    """Windows: the install folder of the Codex desktop app from the Microsoft Store (package OpenAI.Codex), read
    from the per-user package registry; None when it isn't installed. It is under WindowsApps, on no saved PATH."""
    try:
        import winreg
    except ImportError:
        return None
    own = "arm64" if arm else "x64"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STORE_PACKAGES) as packages:
            names = []
            for index in range(4096):
                try:
                    names.append(winreg.EnumKey(packages, index))
                except OSError:
                    break
            rows = []
            for name in names:
                match = _STORE_NAME.fullmatch(name)
                if match and match.group(2).lower() in (own, "neutral"):
                    rows.append((match.group(2).lower() == own, _version_key(match.group(1)), name))
            for _, _, name in sorted(rows, reverse=True):
                with winreg.OpenKey(packages, name) as package:
                    value, kind = winreg.QueryValueEx(package, "PackageRootFolder")
                if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and isinstance(value, str) and ntpath.isabs(value):
                    return value
    except OSError:
        return None
    return None


def _npm_native(root, system, arm, join):
    """The native program in an npm install of @openai/codex (root is the package folder): npm puts only a launcher
    on PATH (codex.cmd, or bin/codex -> codex.js, a Node script a service without node on its PATH cannot run)."""
    if system == "win32":
        package, triple, exe = ("codex-win32-arm64", "aarch64-pc-windows-msvc", "codex.exe") if arm else (
            "codex-win32-x64", "x86_64-pc-windows-msvc", "codex.exe")
    elif system == "darwin":
        package, triple, exe = ("codex-darwin-arm64", "aarch64-apple-darwin", "codex") if arm else (
            "codex-darwin-x64", "x86_64-apple-darwin", "codex")
    elif system.startswith("linux"):
        package, triple, exe = ("codex-linux-arm64", "aarch64-unknown-linux-musl", "codex") if arm else (
            "codex-linux-x64", "x86_64-unknown-linux-musl", "codex")
    else:
        return []
    parent = ntpath.dirname(root) if system == "win32" else posixpath.dirname(root)
    return [join(root, "node_modules", "@openai", package, "vendor", triple, "bin", exe),
            join(parent, package, "vendor", triple, "bin", exe),
            join(root, "vendor", triple, "bin", exe),
            join(root, "vendor", triple, "codex", exe)]


def _children(folder):
    """Sub-folder names, newest version first; none when the folder can't be listed."""
    try:
        names = [name for name in os.listdir(folder) if not name.startswith(".")]
    except OSError:
        return []
    return sorted(names, key=lambda name: (_version_key(name), name), reverse=True)


def codex_candidates(env=None, home=None, system=None, machine=None, store=None):
    """Where Codex's command-line program may be, in the Pro connector's order.

    A service started by the macOS or Windows app does not see the user's shell
    PATH, and Codex's own installs rarely put their copy on it: the ChatGPT app
    keeps one inside its bundle, the Windows Store app one in its package (and
    copies under %LOCALAPPDATA%), OpenAI's installer one under ~/.codex, each
    editor extension one per version, and npm only a launcher that needs node.
    Paths only; nothing is started here. ``store`` is the Store app's folder
    (looked up in the registry when None; "" for none).
    """
    env = os.environ if env is None else env
    home = str(Path.home()) if home is None else home
    system = sys.platform if system is None else system
    windows = system == "win32"
    join = ntpath.join if windows else posixpath.join
    exe = "codex.exe" if windows else "codex"
    machine = (platform.machine() if machine is None else machine).lower()
    arm = machine in ("arm64", "aarch64")
    found = []

    def add(path):
        # npm's launcher link: the native program it would start instead.
        if not windows:
            try:
                real = os.path.realpath(path)
            except (OSError, ValueError):
                real = path
            if _NPM_LAUNCHER.search(real):
                found.extend(_npm_native(posixpath.dirname(posixpath.dirname(real)), system, arm, join))
                return
        found.append(path)

    override = env.get("CODEX_BIN")
    if override:
        add(override)
    path_key = next((k for k in env if k.lower() == "path"), None) if windows else "PATH"
    for folder in (env.get(path_key) or "").split(";" if windows else ":"):
        if folder:
            add(join(folder, exe))
    local = env.get("LOCALAPPDATA") or join(home, "AppData", "Local")
    if windows:
        root = _store_codex_root(arm) if store is None else store
        if root:
            found.append(join(root, "app", "resources", exe))
        # The Store app's copies of its program (one folder per build hash), the newest first.
        copies = join(local, "OpenAI", "Codex", "bin")
        builds = []
        try:
            names = os.listdir(copies)
        except OSError:
            names = []
        for name in names:
            path = join(copies, name, exe)
            try:
                builds.append((os.stat(path).st_mtime, path))
            except OSError:
                continue
        found += [path for _, path in sorted(builds, reverse=True)]
        found.append(join(local, "Programs", "OpenAI", "Codex", "bin", exe))
    # OpenAI's installer (chatgpt.com/codex/install.sh, install.ps1): releases under CODEX_HOME, "current" linked.
    standalone = join(env.get("CODEX_HOME") or join(home, ".codex"), "packages", "standalone")
    found += [join(standalone, "current", "bin", exe), join(standalone, "current", exe)]
    for name in _children(join(standalone, "releases")):
        found += [join(standalone, "releases", name, "bin", exe), join(standalone, "releases", name, exe)]
    target = ("windows" if windows else "macos" if system == "darwin" else "linux") + (
        "-aarch64" if arm else "-x86_64")
    extensions = []
    try:
        editors = sorted(name for name in os.listdir(home) if _EDITOR_DIR.match(name))
    except OSError:
        editors = []
    for editor in editors:
        try:
            names = os.listdir(join(home, editor, "extensions"))
        except OSError:
            continue
        for name in names:
            match = _CODEX_EXTENSION.match(name)
            if match:
                version = tuple(int(part) for part in match.group(1).split("."))
                extensions.append((version, join(home, editor, "extensions", name, "bin", target, exe)))
    found += [path for _, path in sorted(extensions, key=lambda item: item[0], reverse=True)]
    if windows:
        npm = join(env.get("APPDATA") or join(home, "AppData", "Roaming"), "npm", "node_modules", "@openai", "codex")
        found += _npm_native(npm, system, arm, join)
        # winget's portable package (alias, then its folder) and Scoop's app folder and shim.
        found.append(join(local, "Microsoft", "WinGet", "Links", exe))
        winget = join(local, "Microsoft", "WinGet", "Packages")
        for name in sorted(n for n in _children(winget) if n.lower().startswith("openai.codex_")):
            try:
                files = sorted(os.listdir(join(winget, name)))
            except OSError:
                continue
            found += [join(winget, name, f) for f in files
                      if re.fullmatch(r"codex(?:-[a-z0-9_]+-pc-windows-msvc)?\.exe", f, re.IGNORECASE)]
        scoop = env.get("SCOOP") or join(home, "scoop")
        found += [join(scoop, "apps", "codex", "current", "bin", exe), join(scoop, "apps", "codex", "current", exe),
                  join(scoop, "shims", exe)]
    else:
        if system == "darwin":
            app = join("Applications", "ChatGPT.app", "Contents", "Resources", "codex-cli",
                       "CodexCLI.app", "Contents", "MacOS", "codex")
            found += ["/" + app, join(home, app)]
        # Where a CLI install usually goes; a service's PATH often lacks them.
        for folder in (join(home, ".local", "bin"), "/opt/homebrew/bin", "/usr/local/bin"):
            add(join(folder, exe))
        # npm global installs under the usual prefixes and Node version managers, newest Node first.
        prefixes = ["/opt/homebrew", "/usr/local", join(home, ".npm-global"), join(home, ".local"), "/usr"]
        nvm = join(env.get("NVM_DIR") or join(home, ".nvm"), "versions", "node")
        for parent, inside in ((nvm, ()), (join(home, ".asdf", "installs", "nodejs"), ()),
                               (join(home, ".local", "share", "mise", "installs", "node"), ()),
                               (join(home, ".local", "share", "fnm", "node-versions"), ("installation",)),
                               (join(home, "Library", "Application Support", "fnm", "node-versions"), ("installation",))):
            prefixes += [join(parent, name, *inside) for name in _children(parent)]
        roots = [join(prefix, "lib", "node_modules", "@openai", "codex") for prefix in prefixes]
        roots += [join(home, ".volta", "tools", "image", "packages", "@openai", "codex", "lib", "node_modules",
                       "@openai", "codex"),
                  join(home, ".bun", "install", "global", "node_modules", "@openai", "codex")]
        for root in roots:
            found += _npm_native(root, system, arm, join)
    unique = []
    for path in found:
        if path not in unique:
            unique.append(path)
    return unique


def codex_executable():
    """The first runnable Codex program (see codex_candidates), or None. Cached for a minute."""
    now = time.monotonic()
    with _lock:
        cached, at = _CODEX_FOUND["path"], _CODEX_FOUND["at"]
    if at is not None and now - at < _CODEX_TTL and (cached is None or os.path.isfile(cached)):
        return cached
    path = next((candidate for candidate in codex_candidates()
                 if os.path.isfile(candidate) and os.access(candidate, os.X_OK)), None)
    with _lock:
        _CODEX_FOUND.update(at=now, path=path)
    return path


def _project_path(value):
    if not isinstance(value, str):
        return None
    if not value or len(value) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return None
    if not (posixpath.isabs(value) or ntpath.isabs(value)):
        return None
    return ntpath.normpath(value).replace("\\", "/").rstrip("/")


def relocated_project_path(value, preferences):
    """Resolve only explicitly recorded directory moves, at component boundaries."""
    current = _project_path(value)
    if current is None:
        return value
    roots = preferences.get("roots", {})
    seen = set()
    changed = False
    for _ in range(len(roots) + 1):
        folded = current.lower() if ntpath.splitdrive(current)[0] else current
        if folded in seen:
            raise ValueError("Project relocation preferences contain a cycle.")
        seen.add(folded)
        for old, new in sorted(roots.items(), key=lambda item: -len(item[0])):
            compare = old.lower() if ntpath.splitdrive(old)[0] else old
            if folded == compare or folded.startswith(compare + "/"):
                current = new + current[len(old):]
                changed = True
                break
        else:
            return current if changed else value
    raise ValueError("Project relocation preferences contain a cycle.")


def validate_project_preferences(value):
    if (not isinstance(value, dict) or value.get("version") != 1
            or set(value) - {"version", "aliases", "roots"}):
        raise ValueError("Project naming preferences have an unsupported format.")
    aliases, roots = value.get("aliases", {}), value.get("roots", {})
    if not isinstance(aliases, dict) or not isinstance(roots, dict) or max(len(aliases), len(roots)) > 100:
        raise ValueError("Project naming preferences exceed the supported limits.")
    for old, new in aliases.items():
        for label in (old, new):
            if (not isinstance(label, str) or not label.strip() or len(label) > 160
                    or any(ord(c) < 32 or ord(c) == 127 or c in "/\\" for c in label)):
                raise ValueError("Project display names must be plain nonempty labels.")
    for old in aliases:
        seen, current = set(), old
        while current in aliases:
            if current in seen:
                raise ValueError("Project display names contain a cycle.")
            seen.add(current)
            current = aliases[current]
    normalized = {}
    for old, new in roots.items():
        source, destination = _project_path(old), _project_path(new)
        if not source or not destination or source in normalized:
            raise ValueError("Project relocations require distinct absolute directory paths.")
        normalized[source] = destination
    result = {"version": 1, "aliases": dict(aliases), "roots": normalized}
    for root in normalized:
        relocated_project_path(root, result)
    return result


def project_preferences():
    """Private presentation preferences; never part of the usage ledger or exports."""
    path = support_dir() / "project-names.json"
    try:
        if path.is_symlink():
            raise ValueError("Project naming preferences cannot be read safely.")
        with path.open("rb") as stream:
            raw = stream.read(65537)
    except FileNotFoundError:
        return {"version": 1, "aliases": {}, "roots": {}}
    except OSError:
        raise ValueError("Project naming preferences could not be read; recorded names are shown.") from None
    try:
        if len(raw) > 65536:
            raise ValueError
        return validate_project_preferences(json.loads(raw))
    except (ValueError, TypeError, UnicodeError):
        raise ValueError("Project naming preferences are invalid; recorded names are shown. The file was preserved.") from None


def set_project_preferences(value):
    value = validate_project_preferences(value)
    if len(json.dumps(value).encode("utf-8")) > 65536:
        raise ValueError("Project naming preferences exceed the supported size limit.")
    with _lock:
        # Refuse to replace a corrupt or unknown existing preference file.
        project_preferences()
        _write("project-names.json", value)


def project_items(items, local_device, preferences):
    """Display aliases apply locally; directory relocations never alter peer paths."""
    aliases = preferences.get("aliases", {})
    def label(value):
        for _ in range(len(aliases)):
            if value not in aliases:
                break
            value = aliases[value]
        return value
    def display(row, remote):
        out = dict(row)
        if isinstance(out.get("project"), str):
            out["project"] = label(out["project"])
        if not remote and "cwd" in out:
            out["cwd"] = relocated_project_path(out["cwd"], preferences)
        return out
    result = []
    for path, aggregate in items:
        remote = str(path).startswith("peer:") or aggregate.get("_device") not in (None, "", local_device)
        mapped = display(aggregate, remote)
        if isinstance(aggregate.get("sessions"), list):
            mapped["sessions"] = [display(s, remote) for s in aggregate["sessions"]]
        result.append((path, mapped))
    return result


def refresh_interval():
    value = _read("refresh-settings.json").get("seconds", 15)
    return value if type(value) is int and value in REFRESH_INTERVALS else 15


def set_refresh_interval(seconds):
    if type(seconds) is not int or seconds not in REFRESH_INTERVALS:
        raise ValueError("seconds must be one of 0, 15, 60, 300, 900")
    with _lock:
        _write("refresh-settings.json", {"seconds": seconds})



def support_dir():
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "AgentTelemetryNative"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "AgentTelemetryNative"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "AgentTelemetryNative"


def _read(name):
    try:
        value = json.loads((support_dir() / name).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(name, value):
    root = support_dir()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = root / (name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with open(temporary, "x", encoding="utf-8") as file:
            if os.name != "nt":
                os.chmod(temporary, 0o600)
            json.dump(value, file)
        os.replace(str(temporary), str(root / name))
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def status():
    manifest = _read("native-install.json")
    heartbeat = _read("native-status.json")
    control = _read("native-control.json")
    command = manifest.get("command")
    entry = manifest.get("entry")
    installed = (manifest.get("platform") == sys.platform and isinstance(command, list)
                 and bool(command) and all(isinstance(x, str) for x in command)
                 and isinstance(entry, str) and bool(entry) and Path(entry).exists())
    stamp = heartbeat.get("time")
    running = (isinstance(stamp, (int, float)) and 0 <= time.time() - stamp < 15
               and heartbeat.get("generation") == control.get("generation"))
    requested_at = control.get("requested_at")
    failed = (control.get("enabled") is True and not running and isinstance(requested_at, (int, float))
              and time.time() - requested_at > 20)
    return {"supported": sys.platform in ("darwin", "win32"), "installed": bool(installed),
            "running": bool(running), "requested": control.get("enabled") is True,
            "error": "The app has not responded. Try opening it manually or reinstalling." if failed else None,
            "label": "Menu bar app" if sys.platform == "darwin" else "System tray app"}


def action(enabled):
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be a boolean")
    with _lock:
        current = status()
        control = _read("native-control.json")
        if enabled:
            if not current["installed"]:
                raise ValueError("Install the native app first: run python install.py from the repository.")
            if current["running"]:
                if not current["requested"]:
                    raise ValueError("The native app is closing. Wait for it to finish before launching again.")
                return current
            generation = uuid.uuid4().hex
            _write("native-control.json", {"enabled": True, "generation": generation, "requested_at": time.time()})
            command = _read("native-install.json")["command"] + ["--native-generation", generation]
            try:
                subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            except OSError:
                _write("native-control.json", {"enabled": False, "generation": generation})
                raise ValueError("The native app could not be launched. Reinstall it with python install.py.")
        else:
            control["enabled"] = False
            _write("native-control.json", control)
        return status()


def register(generation=None):
    """A manually opened app is enabled; a canceled launch must not revive it."""
    if generation is None:
        generation = uuid.uuid4().hex
        _write("native-control.json", {"enabled": True, "generation": generation})
    if not heartbeat(generation):
        return None
    return generation


def heartbeat(generation, closing=False):
    control = _read("native-control.json")
    enabled = control.get("enabled") is True
    if control.get("generation") != generation or (not enabled and not closing):
        return False
    _write("native-status.json", {"generation": generation, "pid": os.getpid(), "time": time.time()})
    return enabled


def unregister(generation):
    control = _read("native-control.json")
    if control.get("generation") == generation:
        control["enabled"] = False
        _write("native-control.json", control)
        # A stale heartbeat cannot make a later process look running.
        _write("native-status.json", {})


# One-click updates. The dashboard service downloads and checks a release; the app installs it, because only the
# app can quit, replace itself and open again. Three small files beside native-control.json carry it, each tied to
# the app's generation so a request never reaches a later or earlier app:
#   native-update-support.json  app -> service  {"generation"}: this app can install an update
#   native-update.json          service -> app  {"generation", "id", "path", "sha256", "tag", "requested_at"}
#   native-update-status.json   app -> service  {"generation", "state": "installing" | "failed", "error"}
# The request "id" binds a withdraw to that request: a newer request is never taken back by an older one's timeout.
UPDATE_SUPPORT = "native-update-support.json"
UPDATE_REQUEST = "native-update.json"
UPDATE_STATUS = "native-update-status.json"
UPDATE_REFUSED = "The downloaded update didn't check out, so nothing was changed. Use the release page."
_SHA256 = re.compile(r"[0-9a-f]{64}")
_UPDATE_TAG = re.compile(r"v[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(?:-beta\.[1-9][0-9]{0,8})?")


def _running_generation():
    """The generation of the app that is running now, or None."""
    current = status()
    if not current["running"] or not current["requested"]:
        return None
    generation = _read("native-control.json").get("generation")
    return generation if isinstance(generation, str) and generation else None


def announce_update_support(generation):
    """The app, at start: it can install an update the service has checked."""
    if isinstance(generation, str) and generation:
        _write(UPDATE_SUPPORT, {"generation": generation})


def update_supported():
    """True while an app that can install updates is running."""
    generation = _running_generation()
    return generation is not None and _read(UPDATE_SUPPORT).get("generation") == generation


def request_update(path, sha256, tag):
    """The service: hand a verified download to the running app. Returns the request id, or None when no app can take it."""
    generation = _running_generation()
    if (generation is None or _read(UPDATE_SUPPORT).get("generation") != generation
            or not isinstance(sha256, str) or not _SHA256.fullmatch(sha256)
            or not isinstance(tag, str) or not _UPDATE_TAG.fullmatch(tag)):
        return None
    request_id = uuid.uuid4().hex
    with _lock:
        _write(UPDATE_STATUS, {})
        _write(UPDATE_REQUEST, {"generation": generation, "id": request_id, "path": str(path), "sha256": sha256, "tag": tag,
                                "requested_at": time.time()})
    return request_id


def take_update_request(generation):
    """The app: the request meant for it, once (the file is removed), or None."""
    request = _read(UPDATE_REQUEST)
    if not request or request.get("generation") != generation:
        return None
    try:
        (support_dir() / UPDATE_REQUEST).unlink()
    except FileNotFoundError:
        return None
    path, sha256, tag = request.get("path"), request.get("sha256"), request.get("tag")
    if (not isinstance(path, str) or not os.path.isabs(path) or not isinstance(sha256, str)
            or not _SHA256.fullmatch(sha256) or not isinstance(tag, str) or not _UPDATE_TAG.fullmatch(tag)):
        report_update(generation, "failed", UPDATE_REFUSED)
        return None
    return {"path": path, "sha256": sha256, "tag": tag, "id": request.get("id")}


def update_request():
    """The service: the request file as it stands now, {} when there is none (taken or never written)."""
    return _read(UPDATE_REQUEST)


def withdraw_update_request(request_id=None):
    """The service: take back a request no app has taken. With an id, only that request: rename it aside, check
    the id, and put it back when a newer request has taken its place. True when the named request was removed."""
    root = support_dir()
    request_file = root / UPDATE_REQUEST
    aside = root / (UPDATE_REQUEST + "." + uuid.uuid4().hex + ".aside")
    # Under the lock request_update writes with, so no newer request can land between the move and the put-back.
    with _lock:
        try:
            os.replace(str(request_file), str(aside))
        except FileNotFoundError:
            return False
        try:
            held = json.loads(aside.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            held = None
        if request_id is not None and not (isinstance(held, dict) and held.get("id") == request_id):
            # A newer request (or no id from an older service): put it back, never delete it.
            try:
                os.replace(str(aside), str(request_file))
            except OSError as error:
                print("AgentTelemetry: could not restore the pending update request: %s" % error, file=sys.stderr)
            return False
        aside.unlink(missing_ok=True)
        return True


def report_update(generation, state, error=None):
    """The app: what happened to the update it took."""
    if state not in ("installing", "failed"):
        raise ValueError("state must be installing or failed")
    _write(UPDATE_STATUS, {"generation": generation, "state": state,
                           "error": error if isinstance(error, str) else None, "time": time.time()})


def update_report():
    """The service: the app's last report, {} when there is none."""
    report = _read(UPDATE_STATUS)
    return report if report.get("state") in ("installing", "failed") else {}
