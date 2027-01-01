#!/usr/bin/env python3
"""
dashboard.py — Live local usage analytics for your AI coding tools.

Covers Claude Code, Claude Desktop, Codex, GitHub Copilot, Cursor, Antigravity, OpenCode,
Hermes Agent and OpenClaw.
Parses your local interaction logs (no data leaves the machine unless you turn on device
sharing in Settings), aggregates usage by day / model / tool / project / hour, and serves
an interactive dashboard.

    python3 dashboard.py            # serve at http://127.0.0.1:7878
    python3 dashboard.py --port 9000
    python3 dashboard.py --rebuild  # ignore cache, full re-parse

Stdlib only. First run parses everything (one large Codex log makes that take a
moment); results are cached, and subsequent refreshes are incremental & instant.
"""
import os, re, sys, json, time, glob, threading, argparse, shutil, mimetypes, platform, subprocess, copy, hashlib, math
import gzip, hmac, io, ipaddress, secrets, socket, uuid, signal, urllib.parse, urllib.request, urllib.error, unicodedata
import datetime as _dt
import base64, binascii
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if __package__:
    from . import parser as P
    from . import antigravity as AG
    from . import native as N
    from . import session_names as SN
    from . import accounts as A
    from . import ledger_backups as LB
    from . import diagnostics as DG
    from . import session_timeline as ST
    from . import native_activity as NA
    from . import editor_snapshot as ES
    from . import release_notes as RN
    from . import app_update as UI
    from . import replay as RP
    from .local_servers import LocalServerInventory
else:
    # Source checkouts and native app payloads retain their top-level scripts.
    import parser as P
    import antigravity as AG
    import native as N
    import session_names as SN
    import accounts as A
    import ledger_backups as LB
    import diagnostics as DG
    import session_timeline as ST
    import native_activity as NA
    import editor_snapshot as ES
    import release_notes as RN
    import app_update as UI
    import replay as RP
    from local_servers import LocalServerInventory

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = HERE
CACHE_PATH = os.path.join(DATA_DIR, ".usage_cache.json")
CACHE_VERSION = 68


def _configure_data_dir(path):
    """Keep mutable app state outside a packaged, potentially read-only bundle."""
    global DATA_DIR, CACHE_PATH, PEERS_PATH, PEER_DIR
    DATA_DIR = os.path.abspath(os.path.expanduser(path or HERE))
    os.makedirs(DATA_DIR, exist_ok=True)
    CACHE_PATH = os.path.join(DATA_DIR, ".usage_cache.json")
    PEERS_PATH = os.path.join(DATA_DIR, ".peers.json")
    PEER_DIR = os.path.join(DATA_DIR, ".peers")


def _peer_cache_ok(version):
    # Mirrors from every supported ledger generation remain readable. Newer
    # Cursor/Antigravity optional metadata does not invalidate retained history.
    # A v63 device simply has not read compressed Codex rollouts yet; its archived
    # plain entries are the same conversations and deduplicate here.
    return type(version) is int and version in (52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, CACHE_VERSION)

# ---------------------------------------------------------------------------
# In-memory store of per-file aggregates, refreshed on a background interval.
# ---------------------------------------------------------------------------
_lock = threading.Lock()
_state = {"files": {}, "version": CACHE_VERSION}
_cache_error = {"v": None}
_meta = {"last_refresh": 0.0, "last_duration": 0.0, "files": 0, "building": False}
_backup_day = {"key": None}
_restore_tickets = {}
_refresh_sync_lock = threading.Lock()
_sync_manual = 0
_sync_start = uuid.uuid4().hex
_client_snapshot_lock = threading.Lock()
_client_snapshot = {"revision": None, "data": None, "summary": None}


def refresh_sync():
    """A small shared clock, without analytics or ledger writes.

    All local clients sample it once a second and fetch figures on the same
    clock tick. Manual refresh invalidates the tick for every open client.
    Log parsing retains its own --interval cadence.
    """
    seconds = N.refresh_interval()
    tick = int(time.time() // seconds) if seconds else 0
    with _refresh_sync_lock:
        revision = f"{_sync_start}:{seconds}:{tick}:{_sync_manual}"
    return {"seconds": seconds, "revision": revision}


def notify_refresh():
    global _sync_manual
    with _refresh_sync_lock:
        _sync_manual += 1


def _windows_os_label():
    release = platform.release()
    label = f"Windows {release}".strip()
    if release != "10":
        return label
    # Older Python releases call Windows 11 "10". Its first client build is
    # 22000; Server shares the 10.0 version/build family, so exclude it explicitly.
    try:
        if sys.getwindowsversion().product_type != 1:
            return label
        major, minor, build = map(int, platform.win32_ver()[1].split(".")[:3])
    except (AttributeError, OSError, TypeError, ValueError):
        return label
    return "Windows 11" if (major, minor) == (10, 0) and build >= 22000 else label


def _device():
    """The name this machine goes by in its own OS (System Settings > Sharing on a Mac),
    falling back to the bare hostname, plus a short OS label."""
    name, osl = "", ""
    if sys.platform == "darwin":
        try:
            name = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True,
                                  text=True, timeout=2).stdout.strip()
        except (OSError, subprocess.SubprocessError) as e:
            sys.stderr.write(f"[device] scutil failed: {e}\n")
        ver = platform.mac_ver()[0]
        osl = f"macOS {ver}" if ver else "macOS"
    elif os.name == "nt":
        name = os.environ.get("COMPUTERNAME", "")
        osl = _windows_os_label()
    else:
        for path, key in (("/etc/machine-info", "PRETTY_HOSTNAME="), ("/etc/os-release", "PRETTY_NAME=")):
            try:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        if line.startswith(key):
                            val = line.split("=", 1)[1].strip().strip('"')
                            if key.startswith("PRETTY_HOSTNAME"):
                                name = val
                            else:
                                osl = val
            except OSError:
                pass
        osl = osl or "Linux"
    host = platform.node()
    return {"name": name or host.split(".")[0] or "This computer", "host": host, "os": osl}


DEVICE = _device()

# ---------------------------------------------------------------------------
# Version + self-update. The version comes from this checkout's git metadata.
# Apart from opt-in device sharing (see Devices below), only an explicit update check
# or release-notes load contacts GitHub; neither runs on startup or a timer.
# ---------------------------------------------------------------------------
APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _git(*args, timeout=10):
    r = subprocess.run(["git", "-C", APP_DIR, *args], capture_output=True, text=True,
                       timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"git {args[0]} failed")
    return r.stdout.strip()


def _version():
    packaged_version = os.environ.get("AGENT_TELEMETRY_VERSION")
    if packaged_version:
        return {"git": False, "describe": packaged_version}
    try:
        return {"git": True, "commit": _git("rev-parse", "--short", "HEAD"),
                "date": _git("log", "-1", "--format=%cs"),
                "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
                # "v1.4.2" on a release, "v1.4.2-7-g0bb26d6" seven commits past it
                "describe": (subprocess.run(["git", "-C", APP_DIR, "describe", "--tags"],
                                            capture_output=True, text=True, timeout=5).stdout.strip()
                             or None)}
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        sys.stderr.write(f"[version] not a git checkout: {e}\n")
        return {"git": False}


VERSION = _version()


def _release_notes_status():
    """Read locally cached release metadata without contacting GitHub."""
    return RN.ReleaseNotes(APP_DIR, VERSION).status()


# One-click updates for a packaged copy (app_update.py): installs only the release the user's check offered.
UPDATER = UI.UpdateInstaller(packaged=lambda: not VERSION.get("git"))


def _offer_from_check(notes):
    """Remember what a clicked check offered, so Update installs that release and nothing else."""
    latest = notes.get("latest") if isinstance(notes, dict) else None
    tag = latest.get("tag") if isinstance(latest, dict) and notes.get("update_available") else None
    UPDATER.offer(tag if isinstance(tag, str) and tag.startswith("v") else ("v" + tag if isinstance(tag, str) else None))


def _release_notes_check():
    """Fetch notes only for a clicked check, while preserving updater results on failure."""
    service = RN.ReleaseNotes(APP_DIR, VERSION)
    try:
        return service.check()
    except Exception:
        # The Git updater and release-notes API are independent. Keep a failed notes
        # request visible in its own panel without discarding a successful Git result.
        sys.stderr.write("[release-notes] GitHub release notes could not be checked\n")
        try:
            result = service.status()
        except Exception:
            result = {}
        if not isinstance(result, dict):
            result = {}
        result = dict(result)
        result.update(status="unavailable",
                      error="GitHub release notes could not be checked. Try again later.")
        return result


def _upstream():
    """What to update from: this branch's upstream while the remote still has it, else
    the remote's default branch. A feature branch that was merged and then deleted on
    the remote keeps its local tracking ref (a plain fetch never prunes), which would
    read "up to date" forever. Asks the remote, so it runs only from update_action."""
    try:
        up = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    except RuntimeError:
        up = None
    remote = up.split("/", 1)[0] if up else "origin"
    if up and _git("ls-remote", "--heads", remote, "refs/heads/" + up.split("/", 1)[1], timeout=30):
        return up
    m = re.search(r"^ref: refs/heads/(\S+)\s+HEAD$",
                  _git("ls-remote", "--symref", remote, "HEAD", timeout=30), re.M)
    return f"{remote}/{m.group(1) if m else 'main'}"


def update_action(action):
    """check: fetch and report how far behind this checkout is.
    apply: fast-forward to it (never a merge, never over local edits), then restart."""
    if action not in ("check", "apply"):
        raise ValueError("unknown action")
    if not VERSION.get("git"):
        if action == "check":
            return {"current": VERSION, "behind": 0, "ahead": 0, "changes": [],
                    "download_only": True}
        raise ValueError("This packaged copy cannot update itself. Download and install the latest release from "
                         "https://github.com/uttamdeb/agent-telemetry/releases/latest")
    remote = "origin"
    try:
        up = _upstream()
        remote = up.split("/", 1)[0]
        _git("fetch", "--quiet", "--tags", remote, timeout=30)
        # re-read: a release can tag a commit this checkout already has, which is
        # "up to date", so nothing restarts, and the label would name the old tag
        VERSION.update(_version())
        behind = int(_git("rev-list", "--count", f"HEAD..{up}") or 0)
        ahead = int(_git("rev-list", "--count", f"{up}..HEAD") or 0)
        log = _git("log", "--format=%h %cs %s", "-n", "8", f"HEAD..{up}") if behind else ""
    except (RuntimeError, subprocess.SubprocessError) as e:
        raise ValueError(f"Couldn't reach {remote}: {e}")
    info = {"upstream": up, "behind": behind, "ahead": ahead,
            "changes": [ln for ln in log.splitlines() if ln], "current": VERSION}
    if action == "check":
        return info
    if not behind:
        return dict(info, updated=False)
    if _git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("This checkout has local changes; commit or stash them, then update.")
    if ahead:
        raise ValueError(f"This checkout has {ahead} commit(s) not on {up}; update it with git.")
    with _refresh_lock:
        _preserve_ledger_locked()
    try:
        _git("merge", "--ff-only", "--quiet", up, timeout=30)
    except RuntimeError as e:
        raise ValueError(f"Update failed: {e}")
    threading.Thread(target=_restart, daemon=True).start()
    return dict(info, updated=True, restarting=True)


def _restart():
    """Re-exec this process on the new code once the response has gone out."""
    time.sleep(0.8)
    try:
        with _refresh_lock, _lock:
            if not save_cache():
                sys.stderr.write("[update] restart deferred until the ledger can be saved\n")
                return
    except Exception as e:
        sys.stderr.write(f"[update] cache save before restart failed: {e}\n")
        return
    sys.stderr.write("[update] restarting on the new version\n")
    # never carry --rebuild over: it deletes the cache just saved, archived history
    # included (./run.sh --rebuild once, then Update, would wipe the ledger)
    # (argparse also takes any prefix of it, down to --r)
    argv = [a for a in sys.argv if not (len(a) > 2 and "--rebuild".startswith(a))]
    os.execv(sys.executable, [sys.executable, *argv])

_dirty = {"v": True}          # a log was added, replaced or archived: save the cache now
_grew = {"v": False, "saved": 0.0}   # a log was appended to since the last save
CACHE_SAVE_EVERY = 300
_gen = {"v": 0}               # bumped whenever the local data changes (the export's ETag)


def _parse_mark(agg):
    """Where update_file got to in a log: it moves whenever the log was read further, or
    Claude Code recorded another of its compactions beside it (parser._add_model_calls)."""
    return agg and (agg.get("size"), agg.get("mtime"), agg.get("offset"), len(agg.get("model_calls") or ()))
# Only one refresh at a time: the background timer and the Rebuild button can now
# collide, and `gone = [p for p in files ...]` iterating while another thread
# inserts raises "dictionary changed size during iteration".
_refresh_lock = threading.Lock()


def load_cache():
    if not os.path.exists(CACHE_PATH):
        return
    try:
        with open(CACHE_PATH) as f:
            data = json.load(f)
        if (not isinstance(data, dict) or not isinstance(data.get("files"), dict)
                or any(not isinstance(a, dict) for a in data["files"].values())):
            raise ValueError("invalid ledger structure")
    except Exception as e:
        _cache_error["v"] = "Ledger unreadable; original preserved. Restore a backup and restart."
        sys.stderr.write(f"[cache] {type(e).__name__}: {e}; preserving {CACHE_PATH}\n")
        return
    files = data.get("files", {})
    _cache_error["v"] = None
    if data.get("version") == CACHE_VERSION:
        _state["files"] = files
        return
    if data.get("version") in (53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67):
        # Keep all compatible entries through v68. Cursor backfills available
        # stores transactionally via its parser marker; archives cannot be re-read.
        # v64 only adds discovery of compressed Codex rollouts: new entries beside the
        # plain ones (now archived), deduplicated per conversation. Nothing is dropped.
        # v65 moves Codex Fast-tier turns to "(fast)" rows: available Codex logs reparse
        # through their codex_tier_version marker; archived entries stay as they were.
        # v66 adds Replay's per-day "please"/"thank you" counts to available Claude and
        # Codex logs through their courtesy_version marker; archives stay unknown.
        # v67 adds the usage Claude Code billed but didn't log, from available Claude
        # logs through their claude_unlogged_version marker; archives stay without it.
        # v68 raises that marker and codex_tools_version: compactions' exact usage, prompts
        # only when the person wrote them, Codex's real commands. Archives stay as they were.
        _state["files"] = files
        _dirty["v"] = True
        sys.stderr.write("[cache] retaining compatible entries during migration; existing ledger retained\n")
        return
    # Version changed, so the shape may have. Live logs are simply re-parsed from
    # disk — but ARCHIVED entries CANNOT be: their source files are gone. Dropping
    # them would silently destroy history the Storage tab explicitly promises is
    # safe to delete ("the dashboard keeps every session it has already parsed").
    # Keep them: newer fields are read with .get() defaults everywhere, so an
    # old-shape archived entry degrades rather than breaks.
    kept = {p: a for p, a in files.items() if a.get("archived")}
    if kept:
        _state["files"] = kept
        sys.stderr.write(
            f"[cache] version {data.get('version')} -> {CACHE_VERSION}: re-parsing live "
            f"logs, retained {len(kept)} archived session(s) that cannot be re-read\n")


def save_cache():
    if _cache_error["v"]:
        return False
    try:
        _scheduled_backup_locked()
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(_state, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CACHE_PATH)
        _scheduled_backup_locked()
        _meta.pop("cache_error", None)
        return True
    except Exception as e:
        _meta["cache_error"] = "Ledger save failed; will retry: " + str(e)
        sys.stderr.write(f"[cache] save failed: {e}\n")
        return False


def refresh(verbose=False):
    """Scan all sources and incrementally update changed files."""
    with _refresh_lock:
        return _refresh_locked(verbose)


def _refresh_locked(verbose=False):
    t0 = time.time()
    _meta["building"] = True
    proj_map = P._copilot_project_map()
    try:
        found = P.discover()
    except Exception as error:
        DG.begin_scan([])
        DG.record_failure("discovery", "", error)
        DG.finish_scan()
        _meta["building"] = False
        raise
    DG.begin_scan(source for source, _, _ in found)
    files = _state["files"]
    seen = set()
    changed = False
    unread = 0        # compressed Codex logs this scan needed a zstd decoder for and had none
    for i, (source, path, editor) in enumerate(found):
        seen.add(path)
        prev = files.get(path)
        if prev and prev.get("archived"):
            # "archived" is only ever set when a path goes missing, so a log that is
            # back on disk (Codex decompressing a rollout it had compressed) would
            # stay archived: out of live views, though its usage still counts.
            del prev["archived"]
            changed = _dirty["v"] = True
        # Claude, Codex and Copilot logs are appended to and parsed in place: the
        # same dict comes back, grown. So compare where the parse stopped, not just
        # identity, which missed every appended turn: a connected device's pulls
        # stayed "unchanged" for as long as a session kept running.
        mark = _parse_mark(prev)
        try:
            updated = P.update_file(prev, source, path, editor, proj_map)
            if updated is None:                # disappeared between discover and stat
                continue
            # A full reparse rebuilds from what the log holds now; keep what the
            # tool deleted from it (a session, a request) the same way as a log
            # that disappeared. See parser.reconcile.
            updated = P.reconcile(prev, updated, CACHE_VERSION)
            if updated is not prev:
                changed = _dirty["v"] = True
            elif mark != _parse_mark(updated):
                changed = _grew["v"] = True
            files[path] = updated
            DG.record_success(source, path)
        except P.ZstdUnavailable:
            # Not this log's fault: the machine has no zstd decoder. Whatever the
            # ledger already holds for it (an earlier read, or the archived plain
            # copy of the rollout) stays untouched and counted. One note per scan
            # below, not a line per log.
            unread += 1
        except Exception as e:
            # A failed full reparse must not replace the last valid ledger entry
            # with an empty aggregate or advance its signature. Retry next time.
            sys.stderr.write(f"[parse:{source}] {path}: {type(e).__name__}: {e}\n")
            DG.record_failure(source, path, e)
        # The Mac app's starting page reads this line for its progress bar (StartingView.swift); keep its shape.
        if verbose and (i % 5 == 0 or i == len(found) - 1):
            sys.stderr.write(f"\r[scan] {i+1}/{len(found)} files...")
            sys.stderr.flush()
    # Durable ledger: do NOT drop files that disappeared from disk. Claude Code &
    # Codex prune old transcripts (default 30-day retention), but once we've parsed
    # a session its aggregates stay counted here forever. Mark them archived so the
    # UI can distinguish them; their cost/tokens continue to contribute to totals.
    gone = [p for p in files if p not in seen]
    for p in gone:
        if not files[p].get("archived"):
            changed = _dirty["v"] = True
        files[p]["archived"] = True
    if verbose and gone:
        sys.stderr.write(f"\n[ledger] retaining {len(gone)} pruned-from-disk session(s)\n")
    if verbose:
        sys.stderr.write("\n")
    if unread and unread != _meta.get("codex_compressed_unread"):
        # fixed text, no paths; repeated only when the count changes, not every refresh
        sys.stderr.write(f"[codex] {unread} compressed rollout log(s) not read: "
                         "install zstd or use Python 3.14+\n")
    _meta.update(last_refresh=time.time(), last_duration=time.time() - t0,
                 files=len(files), building=False, codex_compressed_unread=unread)
    DG.finish_scan()
    _meta["parse_errors"] = DG.get_scan_report()["errors"]
    if changed:
        _gen["v"] += 1                # a connected device's next pull gets the new data
    # The cache is ~1MB; rewriting it every interval when nothing changed is a
    # pointless few GB of disk writes a day (and this machine is short on space).
    # A log that only grew is saved at most every CACHE_SAVE_EVERY: until then it is
    # re-read from the saved offset on a restart, so nothing is lost meanwhile.
    if _dirty["v"] or (_grew["v"] and time.time() - _grew["saved"] >= CACHE_SAVE_EVERY):
        if save_cache():
            _dirty["v"] = _grew["v"] = False
            _grew["saved"] = time.time()


def _scheduled_backup_locked():
    """At most one on-disk snapshot per UTC day, without delaying normal saves on failure."""
    key = (CACHE_PATH, time.strftime("%Y-%m-%d", time.gmtime()))
    if _backup_day["key"] == key or not os.path.isfile(CACHE_PATH):
        return
    try:
        item = LB.create_backup(CACHE_PATH, expected_version=CACHE_VERSION)
        if item is None or item.get("valid"):
            _backup_day["key"] = key
        _meta.pop("backup_error", None)
    except (OSError, ValueError):
        _meta["backup_error"] = "Automatic backup failed. Check free space and permissions in Settings."
        sys.stderr.write("[backup] automatic backup failed; normal ledger saving continues\n")


def _preserve_ledger_locked():
    """A failed safeguard blocks a destructive action, never the parser's normal saves."""
    if not _cache_error["v"] and not save_cache():
        raise ValueError("The current ledger could not be saved. Retry after checking free space and permissions.")
    try:
        return LB.create_backup(CACHE_PATH, reason="manual", force=True, expected_version=CACHE_VERSION)
    except (OSError, ValueError) as error:
        raise ValueError("A safety backup could not be created. Check free space and permissions before retrying.") from error


def _ledger_summary_locked():
    files = _state["files"]
    return {"files": len(files), "sessions": sum(len(a.get("sessions") or []) for a in files.values()),
            "archived": sum(bool(a.get("archived")) for a in files.values())}


def backup_status():
    with _refresh_lock:
        try:
            return {"backups": LB.list_backups(CACHE_PATH, expected_version=CACHE_VERSION),
                    "error": _meta.get("backup_error")}
        except (OSError, ValueError):
            return {"backups": [], "error": "Backups could not be read. Check directory permissions."}


def backup_action(body):
    with _refresh_lock:
        action = body.get("action")
        if action == "create":
            item = _preserve_ledger_locked()
            if item is None:
                raise ValueError("There is no saved ledger to back up yet.")
            return {"ok": True, "backup": item}
        if action == "preview":
            if not _cache_error["v"] and not save_cache():
                raise ValueError("The current ledger could not be saved. Resolve the save error before restoring.")
            preview = LB.preview_restore(CACHE_PATH, body.get("id"), expected_version=CACHE_VERSION)
            now = time.monotonic()
            for key in list(_restore_tickets):
                if _restore_tickets[key]["expires"] <= now:
                    del _restore_tickets[key]
            if len(_restore_tickets) >= 20:
                _restore_tickets.pop(next(iter(_restore_tickets)))
            ticket = secrets.token_urlsafe(32)
            _restore_tickets[ticket] = {"expires": now + 300, "generation": _gen["v"], "preview": preview}
            summary = preview["summary"]
            metadata = next((b for b in LB.list_backups(CACHE_PATH, expected_version=CACHE_VERSION)
                             if b["id"] == preview["backup_id"]), {})
            return {"ticket": ticket, "backup": dict(metadata, sessions=summary["sessions"]),
                    "current": _ledger_summary_locked(),
                    "warning": "Restoring replaces the current ledger, including archived history. A safety copy of the current ledger is saved first."}
        if action != "restore":
            raise ValueError("Choose create, preview or restore.")
        if body.get("confirmed") is not True:
            raise ValueError("Review and confirm the restore preview first.")
        ticket = body.get("ticket")
        if not isinstance(ticket, str):
            raise ValueError("Review a fresh restore preview first.")
        saved = _restore_tickets.pop(ticket, None)
        if saved is None or saved["expires"] <= time.monotonic():
            raise ValueError("The restore preview expired or was already used. Review a fresh preview.")
        if saved["generation"] != _gen["v"]:
            raise ValueError("Usage changed after the preview. Review a fresh preview before restoring.")
        preview = saved["preview"]
        LB.restore_backup(CACHE_PATH, preview["backup_id"], preview["sha256"],
                          preview["current_sha256"], expected_version=CACHE_VERSION)
        # The validated restore is an explicit request to retain all its entries,
        # including older live entries. Routine load_cache version migration can
        # intentionally drop old live entries, so do not route a restore through it.
        with open(CACHE_PATH, encoding="utf-8") as stream:
            restored = json.load(stream)
        _state.clear()
        _state.update(files=restored["files"], version=CACHE_VERSION)
        _cache_error["v"] = None
        _meta.pop("cache_error", None)
        _gen["v"] += 1
        _dirty["v"] = True
        _grew["v"] = False
        _meta.update(files=len(_state["files"]), building=False)
        _restore_tickets.clear()
        _peer["export"] = None
    notify_refresh()
    return {"ok": True}


def build_diagnostics():
    with _refresh_lock:
        report = DG.get_scan_report()
        unread = int(_meta.get("codex_compressed_unread") or 0)
        if unread:
            # Not an error and not counted as one: those logs are waiting for a decoder.
            note = (f"{unread} compressed log{'' if unread == 1 else 's'} not read: install the "
                    "zstd command or use Python 3.14+, then Refresh.")
            for row in report["sources"]:
                if row["source"] == "codex":
                    row["hint"] = f"{row['hint']} {note}" if row.get("hint") else note
        present = {row["source"] for row in report["sources"]}
        for source in sorted({a.get("source") for a in _state["files"].values() if a.get("source")} - present):
            report["sources"].append({"source": source, "status": "retained_only", "discovered": 0,
                                      "read": 0, "errors": 0, "last_success": None,
                                      "hint": "Only retained history is available. New figures need readable source logs."})
        if _cache_error["v"]:
            report["ledger"] = {"status": "Unreadable", "hint": "Original preserved. Restore a valid backup below."}
        elif _meta.get("cache_error"):
            report["ledger"] = {"status": "Save failed", "hint": "Free disk space and check permissions, then refresh. In-memory figures are retained."}
        else:
            report["ledger"] = {"status": "Available"}
        if _meta.get("backup_error"):
            report["backup_error"] = _meta["backup_error"]
        missing = set()
        for aggregate in _state["files"].values():
            for _, bucket in _record_buckets(aggregate):
                for key, row in bucket.items():
                    date, model = key.split("\t", 1)
                    if model != "(user)" and any(row.get(f) for f in ("in", "out", "cr", "cc")) and not any(P.price_of(model, date)):
                        if aggregate["source"] not in ("opencode", "openclaw") or not row.get("cost"):
                            missing.add(model)
        report["missing_prices"] = sorted(missing)[:100]
        legacy_pb_count = AG.legacy_pb_inventory()
        if legacy_pb_count:
            report["unsupported_formats"] = [{
                "source": "antigravity", "format": "legacy_pb", "count": legacy_pb_count,
                "hint": "Standalone Antigravity legacy .pb conversations are unsupported; file contents were not read.",
            }]
        else:
            report["unsupported_formats"] = []
        return report


def build_session_timeline(device, source, session_id, date_from=None, date_to=None, view="all"):
    """Resolve a full native id from this ledger, never a caller-supplied filename."""
    if view not in ("all", "activity", "requests", "tools", "compactions"):
        raise ValueError("Unknown timeline event view.")
    if source not in ("claude", "codex", "claude-desktop", "copilot", "antigravity", "cursor") or not isinstance(session_id, str) or not 0 < len(session_id) <= 512:
        raise ValueError("Select a supported session with its full native identity.")
    if device != _local_id():
        return {"available": False, "events": [], "truncated": False, "detail": "Source events are available on the original device."}
    with _refresh_lock:
        selected = []
        for aggregate in _state["files"].values():
            if aggregate.get("source") != source or aggregate.get("archived"):
                continue
            if source == "copilot" and not isinstance(aggregate.get("copilot_sdk"), dict):
                continue
            if any(_session_identity(aggregate, s) == session_id for s in aggregate.get("sessions", [])):
                selected.append(aggregate.get("path", ""))
        if not selected:
            return {"available": False, "events": [], "truncated": False, "detail": "The source log is unavailable; retained daily detail is unchanged."}
        known = {(s, os.path.realpath(p)) for s, p, _ in P.discover()}
        verified = {os.path.realpath(path): path for path in selected
                    if (source, os.path.realpath(path)) in known}
        if not verified:
            return {"available": False, "events": [], "truncated": False, "detail": "The original source log could not be verified."}
        if len(verified) != 1:
            return {"available": False, "events": [], "truncated": False, "detail": "More than one original source log matches this session identity; source events are unavailable."}
        path = next(iter(verified.values()))
    # The API resolved the full child identity above. Claude's child records
    # retain the enclosing session UUID in their sessionId field.
    child = SN.claude_child_identity(path) if source == "claude" else ""
    transcript_id = child.split("/", 1)[0] if child == session_id else session_id
    return ST.timeline(source, path, transcript_id, date_from=date_from, date_to=date_to, view=view)


def build_native_activity(observed_at=None):
    """Project a short, private summary from retained local session aggregates."""
    local_device = _local_id_readonly()
    with _refresh_lock:
        items = [(path, aggregate) for path, aggregate in _state["files"].items()
                 if NA.is_local_live_aggregate(aggregate, local_device)]
        path_by_object = {id(aggregate): path for path, aggregate in items}
        unique = _one_per_conversation(items)
        # Subagents and forks may be archived or quiet, so they are looked up in the whole ledger.
        local_items = [(path_by_object.get(id(aggregate), aggregate.get("path", "")), counted)
                       for aggregate, counted in zip(unique, _with_unlogged(
                           unique, [a for a in _state["files"].values()
                                    if a.get("_device") in (None, "", local_device)]))]
        snapshot = NA.project(local_items, observed_at=observed_at,
                              identity=SN.identity, local_device=local_device,
                              display_scope=SN.display_scope)
    names = {}
    if NA.has_display_aliases(snapshot):
        try:
            # Private name preferences are read only for eligible local children,
            # after releasing the parser lock.
            names = SN.display_names()
        except (OSError, ValueError):
            names = {}
    return NA.apply_display_aliases(snapshot, names, SN.display_name)


# ---------------------------------------------------------------------------
# Merge per-file aggregates → a single dataset payload for the frontend.
# ---------------------------------------------------------------------------
def _cost(source, model, inp, out, cr, cc5, cc1, cc_fallback=0, date=None, logged_cost=None, ws=0, long_context=None):
    # opencode's SQLite store logs the actual per-message cost; prefer it over a
    # list-price estimate. Callers pass None (not 0.0) when there is no logged
    # figure — the older opencode JSON layout records no cost at all, and
    # treating its 0.0 as authoritative would zero out those installs.
    if source == "opencode" and logged_cost is not None:
        return logged_cost
    # OpenClaw logs its own per-response estimate; it is used only for a model we
    # have no verified price for, so every priced model still bills the same way
    # whichever tool ran it
    if source == "openclaw" and logged_cost and not any(P.price_of(model, date)):
        return logged_cost
    # date-aware: usage from before a vendor price change bills at that day's rate
    pin, pout, pcw5, pcw1, pcr = P.price_of(model, date)
    # if a record only has the untiered total (cc_fallback), bill it at the 5-min rate
    if cc_fallback and not (cc5 or cc1):
        cc5 = cc_fallback
    # A cache write is still input the model read. A model with no published write
    # rate (most OpenAI rows, and a GPT-5.6 day priced from PRICE_HISTORY, whose old
    # page listed none) bills it at the plain input rate, never at $0.
    pcw5 = pcw5 or pin
    pcw1 = pcw1 or pcw5
    cost = (inp * pin + out * pout + cr * pcr + cc5 * pcw5 + cc1 * pcw1) / 1_000_000.0
    if long_context and any(long_context):
        high = P.price_of(model, date, long_context=True)
        base = (pin, pout, pcw5, pcw1, pcr)
        cost += sum(n * (h - b) for n, h, b in zip(long_context, high, base)) / 1_000_000.0
    return cost + ws * P.WEB_SEARCH_USD


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _conversation_key(path, agg):
    """Cache entries that hold the SAME conversation. Codex's archive feature
    moves a rollout into archived_sessions/: the old path stays in the ledger as
    archived while the new one parses live. Codex also replaces an idle rollout
    with <rollout>.jsonl.zst, so the plain entry (archived once its file is gone)
    and the compressed one are one conversation too. A Copilot chat can sit under
    two paths too: <uuid>.json and <uuid>.jsonl across its storage-format
    migration, or the same chat in Cursor's storage after Cursor imported VS Code's.
    Every copy used to be counted in full. Copies are deduplicated within a device:
    an imported conversation must not hide another device's usage."""
    src = agg.get("source")
    device = agg.get("_device")              # None is this machine's own ledger
    if src == "claude" and device is None and os.path.isabs(path):
        # Local directory aliases can leave an older ledger entry beside the
        # physical path. Keep both entries on disk, but count their usage once.
        # Never resolve another device's paths against this machine's filesystem.
        return (device, "claude", os.path.realpath(path))
    if src == "codex":
        return (device, "codex", P._codex_leaf(path))
    if src == "copilot":
        m = _UUID.search(P._leaf(path)) or _UUID.search(path)
        return (device, "copilot", m.group(0)) if m else None
    if src == "antigravity":
        # One SQLite database represents one Antigravity conversation. App, IDE,
        # and CLI copies can share the same conversation UUID under distinct roots.
        # Use only a full UUID; unknown filenames must remain separately counted.
        identity = agg.get("conversation_id")
        if not isinstance(identity, str) or not identity:
            identity = P._leaf(path)
        leaf = identity.replace("\\", "/").rsplit("/", 1)[-1]
        if leaf.lower().endswith(".db"):
            leaf = leaf[:-3]
        if _UUID.fullmatch(leaf):
            return (device, "antigravity", leaf.lower())
    return None


def _session_identity(aggregate, session):
    """Return a source-native id without falling back to Cursor's short display id."""
    if aggregate.get("source") == "cursor":
        for field in ("native_id", "_sid"):
            value = session.get(field)
            if (isinstance(value, str) and 0 < len(value) <= 512
                    and not any(ord(char) < 32 or ord(char) == 127 for char in value)
                    and "/" not in value and "\\" not in value):
                return value
        return ""
    return SN.identity(aggregate, session)


def _one_per_conversation(items):
    """Keep one copy of each conversation: the fullest (a later copy is a superset
    of an earlier one), then the live one, then the newest."""
    best, out = {}, []
    migrated = {}
    for _, agg in items:
        if agg.get("source") == "opencode" and "opencode_ids" in agg:
            migrated.setdefault(agg.get("_device"), set()).update(
                tuple(x) for x in agg["opencode_ids"])
    for path, agg in items:
        if agg.get("source") == "opencode" and "opencode_messages" in agg:
            known = migrated.get(agg.get("_device"), set())
            messages = agg["opencode_messages"]
            remaining = [m for m in messages if tuple(m["id"]) not in known]
            if len(remaining) != len(messages):
                if not remaining:
                    continue
                agg = _opencode_remainder(agg, remaining)
        k = _conversation_key(path, agg)
        if k is None:
            out.append(agg)
            continue
        act = sum(r.get("asst", 0) + r.get("user", 0) + r.get("in", 0) + r.get("out", 0)
                  + r.get("cr", 0) + r.get("cc", 0) for r in agg.get("records", {}).values())
        rank = (act, not agg.get("archived"), agg.get("mtime") or 0)
        if k not in best or rank > best[k][0]:
            best[k] = (rank, agg)
    return out + [a for _, a in best.values()]


def _unlogged_runs(agg):
    """A Claude main transcript's runs with usage its log lacks (parser._claude_cost_state),
    checked: a paired device or a backup can send anything. Taken off, since the totals
    include them too: what a shortened log lost and the ledger kept (`_retained`), and the
    compactions recorded outside the log (`model_calls`), each from the run it fell in."""
    found = agg.get("unlogged")
    if (agg.get("source") not in ("claude", "claude-desktop") or agg.get("subagent")
            or not isinstance(found, dict) or not isinstance(found.get("runs"), list)):
        return []
    size = len(P.UNLOGGED_FIELDS)
    kept = {}
    for key, row in (((agg.get("_retained") or {}).get("dims") or {}).get("records") or {}).items():
        spare = kept.setdefault(P.claude_row_model(key.partition("\t")[2]), [0] * size)
        for i, field in enumerate(P.UNLOGGED_FIELDS):
            spare[i] += int(row.get(field) or 0)
    runs = []
    for run in found["runs"][:20_000]:
        if not isinstance(run, dict) or not isinstance(run.get("gap"), dict) or not isinstance(run.get("days"), dict):
            continue
        days = {d: w for d, w in run["days"].items()
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and type(w) is int and 0 < w <= 10**12}
        gap = {}
        for model, row in run["gap"].items():
            if (not model or len(model) > 160 or "\t" in model or not isinstance(row, list) or len(row) != size
                    or any(type(n) is not int or not 0 <= n <= 10**13 for n in row)):
                continue
            spare = kept.get(model)
            if spare:
                taken = [min(a, b) for a, b in zip(row, spare)]
                row = [a - b for a, b in zip(row, taken)]
                kept[model] = [a - b for a, b in zip(spare, taken)]
            if any(row):
                gap[model] = row
        if days and gap:
            runs.append({"first": run.get("first") is True, "days": days, "gap": gap,
                         "after": P._from_iso(run.get("after")), "end": P._from_iso(run.get("end")),
                         "before": P._from_iso(run.get("before"))})
    for stamp, model, usage in (agg.get("model_calls") or {}).values():
        at, (inp, out, cr, _, cc5, cc1, _, ws) = P._from_iso(stamp), usage
        for run in runs:
            if (not run["after"] or at > run["after"]) and (not run["before"] or at < run["before"]):
                gap, row = run["gap"], P.claude_row_model(model)
                if row in gap:
                    gap[row] = [max(0, a - b) for a, b in zip(gap[row], (inp, out, cr, cc5, cc1, ws))]
                break
    return [run for run in runs if any(map(any, run["gap"].values()))]


def _spread(amount, days):
    """Whole numbers per day in proportion to `days`' weights, summing to `amount`."""
    left, weight, out = amount, sum(days.values()), {}
    for day, w in sorted(days.items()):
        out[day] = left * w // weight
        left, weight = left - out[day], weight - w
    return out


def _with_unlogged(files, everything=None):
    """Add the usage Claude Code billed but didn't log to its main sessions, as an
    estimate: each touched row and session also carries that part alone in `est`.

    The totals it comes from cover subagents, whose own transcripts are counted by
    themselves, so all usage of any that overlaps a run is taken off that run. Chats
    that share a start are forks of one another (a fork inherits the original's totals,
    even for replies it didn't copy): only the first to close keeps its first run.
    Every rule can only lower the estimate. Returns copies; the ledger never changes.

    `everything`: where to look for subagents and forks when `files` is only a part."""
    found = {id(agg): runs for agg in files if (runs := _unlogged_runs(agg))}
    if not found:
        return files
    parents, children, opened = {}, {}, {}
    for agg in files:
        if id(agg) in found and (key := _claude_parent_key(agg.get("path"))):
            parents[id(agg)] = (agg.get("_device"), key)
    wanted = set(parents.values())
    for agg in files if everything is None else everything:
        if agg.get("source") not in ("claude", "claude-desktop"):
            continue
        if agg.get("subagent"):
            key = _claude_parent_key(agg.get("path"), child=True)
            if key and (agg.get("_device"), key[0]) in wanted:
                children.setdefault((agg.get("_device"), key[0]), []).append(agg)
        elif isinstance(agg.get("unlogged"), dict):
            start, closed = agg["unlogged"].get("start"), P._from_iso(agg["unlogged"].get("closed"))
            if type(start) is int and closed:
                opened.setdefault((agg.get("_device"), start), []).append((closed.timestamp(), str(agg.get("path"))))
    out = []
    for agg in files:
        extra = {}
        # Without its place in Claude Code's own layout, its subagents can't be found.
        for run in found.get(id(agg), ()) if id(agg) in parents else ():
            if run["first"]:
                start = agg["unlogged"].get("start")
                family = opened.get((agg.get("_device"), start)) if type(start) is int else None
                if not family or min(family)[1] != str(agg.get("path")):
                    continue
            gap = {model: list(row) for model, row in run["gap"].items()}
            for child in children.get(parents[id(agg)], ()):
                began, ended = P._from_iso(child.get("first_ts")), P._from_iso(child.get("last_ts"))
                if began and ended and ((run["after"] and ended <= run["after"])
                                        or (run["before"] and began >= run["before"])):
                    continue
                for key, row in child.get("records", {}).items():
                    left = gap.get(P.claude_row_model(key.partition("\t")[2]))
                    for i, field in enumerate(P.UNLOGGED_FIELDS if left else ()):
                        left[i] = max(0, left[i] - int(row.get(field) or 0))
            for model, row in gap.items():
                for i, amount in enumerate(row):
                    for day, part in _spread(amount, run["days"]).items() if amount else ():
                        slot = extra.setdefault(f"{day}\t{model}", dict.fromkeys(P.UNLOGGED_FIELDS, 0))
                        slot[P.UNLOGGED_FIELDS[i]] += part
        out.append(_add_unlogged(agg, extra) if extra else agg)
    return out


def _add_unlogged(agg, extra):
    agg, whole = dict(agg), dict.fromkeys(P.UNLOGGED_FIELDS + ("cc",), 0)
    agg["records"] = records = dict(agg.get("records") or {})
    for key, est in extra.items():
        est = {**est, "cc": est["cc5"] + est["cc1"]}
        records[key] = row = {**_zero(), **records.get(key, {}), "est": est}
        for field, n in est.items():
            row[field] += n
            whole[field] += n
    if len(agg.get("sessions") or ()) == 1:
        session = dict(agg["sessions"][0])
        for field, n in whole.items():
            session[field] = (session.get(field) or 0) + n
        agg["sessions"] = [session]
    return agg


def _opencode_remainder(original, messages):
    """Project a legacy ledger without DB-backed copies; retain the raw ledger."""
    agg = P._blank_agg("opencode", original["path"])
    for field in ("project", "editor", "title", "branch", "archived", "_device", "mtime", "size"):
        if field in original:
            agg[field] = original[field]
    weights = {}
    for msg in messages:
        date, model = msg["key"].split("\t", 1)
        row = P._rec(agg, date, model)
        for field, value in msg["usage"].items():
            row[field] = row.get(field, 0) + value
            agg["totals"][field] = agg["totals"].get(field, 0) + value
        dt = P._from_iso(msg["ts"])
        P._bump_time(agg, dt, sum(msg["usage"].get(k, 0) for k in ("in", "out", "cr", "cc")), 1)
        for name in msg["tools"]:
            key = date + "\t" + name
            agg["tools"][key] = agg["tools"].get(key, 0) + 1
        weights[model] = weights.get(model, 0) + msg["usage"].get("in", 0) + msg["usage"].get("out", 0)
    agg["state"]["dom_model"] = max(weights, key=weights.get)
    P._finalize_session(agg, "opencode", agg["path"])
    return agg


def _did_something(s):
    """A session with a turn or completed compaction — the list and per-project
    session count must agree on what counts as one."""
    return bool(s.get("asst") or s.get("req") or s.get("in") or s.get("user") or s.get("compactions"))


def build_account_payload():
    # Copy only private metadata under the parser lock, then release it before
    # waiting on a possibly slow opt-in CLI lookup. Usage refresh stays available.
    with _refresh_lock:
        aggregates = [{"source": a.get("source"), "path": a.get("path", ""),
                       "account_metadata": copy.deepcopy(a.get("account_metadata") or {})}
                      for a in _state["files"].values()]
        device = _local_id()
    return A.build_accounts(aggregates, device)


def build_payload():
    # Parsers append to nested record dictionaries in place. Hold the same lock
    # as refresh so a response is consistent and iteration cannot race an append.
    with _refresh_lock:
        return _build_payload_locked()


# ---------------------------------------------------------------------------
# Replay 2026 (replay.py builds the facts; static/replay.js draws them)
# ---------------------------------------------------------------------------
# How long making a Replay waits for paired devices, in all.
REPLAY_PEER_BUDGET = 6.0
# Other ways to reach the owner's devices for Replay, registered by a downstream
# build (Pro asks the devices on its account). Each source has
#   refresh(budget)  ask its devices again, returning within `budget` seconds
#   copies()         [{"device": id, "name": str, "os": str, "synced": time or None,
#                      "status": "ok" | "stale" | "off" | "update" | "offline",
#                      "data": RP.portable(...) or None}]
# Copies of the same logs as this device or a paired one are left out (two apps on
# one machine), so nothing counts twice. See docs/replay.md.
REPLAY_SOURCES = []


def _replay_files(skip_peers=()):
    """The same de-duplicated aggregates /api/data reads, this device's and paired ones'."""
    with _lock:
        items = list(_state["files"].items())
    local = _local_id()
    preferences, _ = _project_preferences()
    items += [(k, a) for k, a in _peer_items() if k.split(":", 2)[1] not in skip_peers]
    items = N.project_items(items, local, preferences)
    return _with_unlogged(_one_per_conversation(items)), local


def replay_portable(open_source=True):
    """This device's own year for another of the owner's devices (RP.portable): its
    own logs only, never a paired device's copy, read once more first as
    build_replay does. `open_source=False` names no repository and asks GitHub
    nothing: a downstream build passes it when the owner doesn't share project names."""
    with _refresh_lock:
        try:
            _refresh_locked(verbose=False)
        except Exception as e:      # the year as the ledger stands
            sys.stderr.write(f"[replay] reading the latest logs: {e}\n")
        with _lock:
            items = list(_state["files"].items())
        local = _local_id()
        preferences, _ = _project_preferences()
        files = _with_unlogged(_one_per_conversation(N.project_items(items, local, preferences)))
        return RP.portable(files, local, home=os.path.expanduser("~"), through=_dt.date.today(),
                           repos=_replay_public_repos if open_source else None)


def _replay_source_refresh(source, budget):
    try:
        source.refresh(budget)
    except Exception as e:      # Replay still opens with the copies it has
        sys.stderr.write(f"[replay] asking other devices: {type(e).__name__}: {e}\n")


def _replay_copies(paired=True):
    """The copies registered sources hold, newest first, without any that repeat
    this device's logs or another copy's. A paired device's copy gives way to a
    newer copy of the same logs, or of the same device (the pairing id a copy names);
    it returns the ids of paired devices left out.
    `paired=False`: the paired devices are left out anyway, so no copy gives way."""
    copies = []
    for source in REPLAY_SOURCES:
        try:
            got = source.copies()
        except Exception as e:
            sys.stderr.write(f"[replay] other devices' copies: {type(e).__name__}: {e}\n")
            continue
        copies += [c for c in got or () if isinstance(c, dict) and isinstance(c.get("device"), str)]
    if not copies:
        return [], set()
    with _lock:
        local_ids = RP.conversation_ids(a for _, a in _state["files"].items())
    local = _local_id()
    paired_aggs = {d["id"]: [] for d in (_devices_meta() if paired else ()) if not d["local"]}
    for key, agg in (_peer_items() if paired else ()):
        paired_aggs.setdefault(key.split(":", 2)[1], []).append(agg)
    paired_ids = {pid: RP.conversation_ids(aggs) for pid, aggs in paired_aggs.items()}
    paired_last = {pid: max((k.split("\t", 1)[0] for a in aggs for k in (a.get("records") or {})), default="")
                   for pid, aggs in paired_aggs.items()}

    def through(c):
        data = c.get("data")
        return data["through"] if isinstance(data, dict) and isinstance(data.get("through"), str) else ""

    kept, skip = [], set()
    for c in sorted(copies, key=lambda c: (through(c), c.get("synced") or 0), reverse=True):
        data = c.get("data")
        if isinstance(data, dict):
            seen, rate, origin = data.get("seen"), data.get("seen_rate"), data.get("device")
            if origin == local or RP.same_logs(seen, rate, local_ids):
                continue                    # this machine, read by another app
            if any(RP.same_logs(seen, rate, k["data"].get("seen"), k["data"].get("seen_rate"))
                   for k in kept if isinstance(k.get("data"), dict)):
                continue                    # an older copy of logs already in
            older = [pid for pid, ids in paired_ids.items() if pid == origin or RP.same_logs(seen, rate, ids)]
            if any(through(c) < paired_last[pid] for pid in older):
                continue                    # the paired device's own copy is newer
            skip.update(older)
        kept.append(c)
    return kept, skip


def _replay_open_source_path():
    return os.path.join(N.support_dir(), RP.OPEN_SOURCE_FILE)


def _replay_slugs(folders):
    return {pid: slug for pid, folder in folders.items() if (slug := RP.git_origin(folder))}


def _replay_licenses(folders, slugs, pids):
    """The license each repository's checkout carries, for the projects `pids`; GitHub names
    are case-insensitive, so two checkouts spelling one repository differently are one
    repository, under the first spelling (which `spelling` maps back to)."""
    licenses, spelling = {}, {}
    for pid in sorted(p for p in pids if p in slugs):
        slug = spelling.setdefault(slugs[pid].casefold(), slugs[pid])
        if not licenses.get(slug):
            licenses[slug] = RP.checkout_license(folders[pid])
    return licenses, spelling


# How long this device's copy for another device's Replay waits for GitHub. The answers
# are kept (and asked again after a day), so a slow one is in that device's next Replay.
REPLAY_COPY_CHECK_BUDGET = 2.0


def _replay_public_repos(folders, budget=REPLAY_COPY_CHECK_BUDGET):
    """This device's projects whose checkout is a public GitHub repository with a recognised
    license, as RP.portable shares them: {project id: {"slug", "license"}}. Asked of GitHub
    as build_replay asks (another device is making its Replay), never a project without a
    license; only public ones are named in the copy."""
    slugs = _replay_slugs(folders)
    licenses, spelling = _replay_licenses(folders, slugs, slugs)
    candidates = sorted(slug for slug, spdx in licenses.items() if spdx)
    if not candidates:
        return {}
    try:
        stored = RP.refresh_open_source(_replay_open_source_path(), candidates, budget=budget)
    except OSError as e:        # the copy still goes, without repositories
        sys.stderr.write(f"[replay] open-source answers for another device: {e}\n")
        return {}
    public = {k for k, v in RP.fresh_answers(stored, RP.SHARE_MAX_AGE).items() if v.get("public")}
    out = {}
    for pid, slug in slugs.items():
        first = spelling.get(slug.casefold())
        if first and licenses.get(first) and slug.casefold() in public:
            out[pid] = {"slug": first, "license": licenses[first]}
    return out


def _replay_shared_public():
    """The repositories this device found public lately (RP.SHARE_MAX_AGE), lowercased:
    the ones its peer export may name. An export never asks GitHub."""
    try:
        stored = RP.load_open_source(_replay_open_source_path()) or {}
    except OSError as e:
        sys.stderr.write(f"[devices] open-source answers: {e}\n")
        stored = {}
    return frozenset(k for k, v in RP.fresh_answers(stored, RP.SHARE_MAX_AGE).items() if v.get("public"))


def _peer_repo_lookup(public, items=()):
    """For the peer export: a folder's public, licensed GitHub repository, if it is among
    `public` (_replay_shared_public: the answers this device kept when it last made a
    Replay, or a copy). Each folder is read once per export.

    `lookup(folder, label)`: a log or session with no folder of its own (OpenCode's,
    Hermes', OpenClaw's and Cursor's stores record none per session) is the folder with
    its project label when this device has exactly one, as RP.collect() resolves it
    for this device's own Replay; `items` are this device's (path, aggregate) pairs."""
    folders = {}
    for _, agg in items:
        if isinstance(agg, dict) and isinstance(agg.get("cwd"), str) and agg["cwd"]:
            label = RP.display_text(agg.get("project") or "").casefold()
            if label:
                folders.setdefault(label, {})[RP._norm_path(agg["cwd"])] = agg["cwd"]
    seen = {}

    def folder_of(folder, label):
        if isinstance(folder, str) and folder:
            return folder
        found = folders.get(RP.display_text(label or "").casefold()) if public else None
        return next(iter(found.values())) if found and len(found) == 1 else None

    def lookup(folder, label=None):
        folder = folder_of(folder, label)
        if not public or not folder:
            return None
        if folder not in seen:
            slug, repo = RP.git_origin(folder), None
            if slug and slug.casefold() in public:
                spdx = RP.checkout_license(folder)
                repo = {"slug": slug, "license": spdx} if spdx else None
            seen[folder] = repo
        return seen[folder]
    return lookup


def build_replay(paired=True, open_source=True):
    """Replay's facts, from the logs as they are now: the background refresh runs every
    --interval seconds, so read once more first and the film includes the last minute too.
    `paired=False` leaves out the devices paired here (a source's copies still count):
    Pro's web view uses it when its owner doesn't share other devices' usage.
    `open_source=False` makes it without the open-source chapter and asks GitHub nothing:
    Pro's web view, when its owner doesn't share project names."""
    # Paired devices are asked again meanwhile, so their latest days are in it too;
    # one that doesn't answer within a few seconds keeps its last copy, and the
    # coverage line says from when.
    pulling = [threading.Thread(target=sync_peers_now, name="replay-peers", daemon=True)] if paired else []
    left_out = set() if paired else {d["id"] for d in _devices_meta() if not d["local"]}
    pulling += [threading.Thread(target=_replay_source_refresh, args=(source, REPLAY_PEER_BUDGET),
                                 name="replay-devices", daemon=True) for source in REPLAY_SOURCES]
    for thread in pulling:
        thread.start()
    with _refresh_lock:
        try:
            _refresh_locked(verbose=False)
        except Exception as e:      # Replay still opens, with the ledger as it stood
            sys.stderr.write(f"[replay] reading the latest logs: {e}\n")
    waited = time.monotonic() + REPLAY_PEER_BUDGET + 1
    for thread in pulling:
        thread.join(max(0.0, waited - time.monotonic()))
    with _refresh_lock:
        copies, skip = _replay_copies(paired)
        skip |= left_out
        files, local = _replay_files(skip)
        today = _dt.date.today()
        data = RP.collect(files, local, home=os.path.expanduser("~"), through=RP.window(today),
                          copies=[c for c in copies if isinstance(c.get("data"), dict)])
    devices = [d for d in _devices_meta() if d["id"] not in skip]
    devices += [{"id": c["device"], "name": c.get("name") or "Other device", "os": c.get("os") or "",
                 "local": False, "synced": c.get("synced"), "status": c.get("status"),
                 "error": c.get("status") in ("stale", "update", "offline") or None} for c in copies]
    slugs = _replay_slugs(data["folders"]) if open_source else {}
    active = {r["project"] for r in data["rows"] if r["user"] and r["project"]}
    # The license is read from each project's own checkout, so a project without a
    # recognised license file is never asked about: its repository name stays here.
    # GitHub names are case-insensitive: two checkouts spelling one repository differently
    # are one candidate, under the first spelling.
    licenses, _ = _replay_licenses(data["folders"], slugs, active)
    candidates = sorted(slug for slug, spdx in licenses.items() if spdx)
    # Which of them are public: asked of GitHub as the Replay is made (kept for a day), so
    # the open-source chapter is in it whenever there is one. A check that couldn't finish
    # says so ("status") rather than leaving the chapter out silently.
    path = _replay_open_source_path()
    if candidates:
        stored = RP.refresh_open_source(path, candidates)
    else:       # nothing to ask, but what this device found lately still counts (below)
        try:
            stored = (RP.load_open_source(path) or {}) if open_source else {}
        except OSError as e:
            sys.stderr.write(f"[replay] open-source answers: {e}\n")
            stored = {}
    status = RP.open_source_status(path, candidates) if candidates else "ok"
    # The other devices' own public repositories, as each found them from its checkouts
    # (each of their rows names its own): a project worked on there has no folder here.
    # Where this device has its own answer from the last day (RP.RECHECK_AFTER) about
    # the same repository, that stands, even without a checkout here now (a "not
    # public" too); an older answer kept here, or a check that didn't finish, gives way
    # to theirs.
    answers = dict(stored.get("repos") or {})
    mine = set(RP.fresh_answers(stored, RP.RECHECK_AFTER))
    for repo in (data.get("shared_repos") or {}).values() if open_source else ():
        key = repo["slug"].casefold()
        if not any(spdx for slug, spdx in licenses.items() if slug.casefold() == key):
            licenses[repo["slug"]] = repo["license"]
        if key not in mine:
            for old in [k for k in answers if k.casefold() == key]:
                answers.pop(old)
            answers[repo["slug"]] = {"public": True}
    found = RP.open_source_activity(data["rows"], slugs, answers, licenses) if open_source else None
    profile = RP.profile(data["rows"], data["hourly"], data["courtesy"], data["labels"],
                         devices, local, today, open_source=found,
                         hourly_devices=data["hourly_devices"],
                         courtesy_devices=data["courtesy_devices"],
                         models=data["models"], maker_of=P.vendor_of)
    name = re.match(r"\s*([^\W\d_][\w.\-]{0,30})['’]s\b", DEVICE.get("name") or "")
    return {"profile": profile, "generated_at": time.time(),
            "name_hint": name.group(1) if name else "",
            "open_source": {"candidates": len(candidates), "checked_at": stored.get("checked_at"),
                            "status": status,
                            "checked": len([s for s in candidates if s.casefold() in
                                            {k.casefold() for k in (stored.get("repos") or {})}])}}


def set_session_name(body):
    """Confirm a native rename or a strictly local Claude-child display name."""
    device, source, session_id = (body.get(k) for k in ("device", "source", "id"))
    if any(not isinstance(v, str) or not v or len(v) > 512 for v in (device, source, session_id)):
        raise ValueError("Expected device, source and session id.")
    if device != _local_id():
        raise ValueError("Rename this session on its source device.")
    with _refresh_lock:
        discovered = {(s, os.path.realpath(p)) for s, p, _ in P.discover()}
        matches = []
        for candidate in _state["files"].values():
            if candidate["source"] != source: continue
            if (source, os.path.realpath(candidate.get("path", ""))) not in discovered: continue
            # A session the tool deleted is kept for its usage only; there is no
            # source record left to rename.
            session = next((s for s in candidate.get("sessions", [])
                            if not s.get("retained") and SN.identity(candidate, s) == session_id), None)
            if session is not None and os.path.isfile(candidate.get("path", "")):
                matches.append((candidate, session))
        if not matches:
            raise ValueError("The original session log is unavailable. Its telemetry is preserved.")
        if len(matches) != 1:
            raise ValueError("More than one source matches this session identity. A name cannot be changed safely.")
        aggregate, session = matches[0]
        path = aggregate["path"]
        original = session.get("title") or session.get("project") or session_id
        subagent = bool(session.get("subagent"))
        display_only = SN.display_scope(source, path, subagent)
        if body.get("action") == "preview":
            if display_only:
                return SN.prepare_display(device, source, path, session_id, body.get("name"), original, subagent)
            return SN.prepare(device, source, path, session_id, body.get("name"), original)
        if body.get("action") != "rename":
            raise ValueError("Review the name-change preview before saving.")
        if display_only:
            result = SN.commit_display(body.get("ticket"), device, source, path, session_id, body.get("confirmed"))
            notify_refresh()
            return result
        result = SN.commit(body.get("ticket"), device, source, path, session_id, body.get("confirmed"))
        # Parse the metadata through the existing source parser. No cache rebuild,
        # archived-history deletion or modifications to billed usage are involved.
        try:
            updated = P.update_file(aggregate, source, path, aggregate.get("editor"), {})
            if source == "codex":
                P._finalize_session(updated, source, path)
            updated = P.reconcile(aggregate, updated, CACHE_VERSION)
            for key, value in list(_state["files"].items()):
                if value is aggregate: _state["files"][key] = updated
            _dirty["v"] = True
            _gen["v"] += 1
            if save_cache(): _dirty["v"] = False
        except Exception as error:
            sys.stderr.write(f"[session-name:{source}] dashboard refresh pending: {type(error).__name__}: {error}\n")
            result["warning"] = "The tool's name was saved; the dashboard will retry its metadata refresh."
        result["title"] = result["name"]
    notify_refresh()
    return result


def client_snapshot():
    """Freeze both HTTP views for this display tick, even if parsing finishes between requests.

    Serialize while holding the parser lock: session dictionaries can still share
    nested fields with the ledger. Only the serialized snapshot is retained.
    This is transient display state, never saved into the durable ledger.
    """
    with _client_snapshot_lock:
        revision = refresh_sync()["revision"]
        if revision != _client_snapshot["revision"]:
            with _refresh_lock:
                payload = _build_payload_locked()
                today = time.strftime("%Y-%m-%d")
                rows = [row for row in payload["records"] if row["date"] == today]
                summary = {"date": today,
                           "tokens": sum(sum(int(row.get(field) or 0) for field in
                                             ("in", "out", "cr", "cc")) for row in rows),
                           "spend": round(sum(float(row.get("cost") or 0) for row in rows), 2)}
                data_json, summary_json = json.dumps(payload), json.dumps(summary)
            _client_snapshot.update(revision=revision, data=data_json, summary=summary_json)
        return _client_snapshot["data"], _client_snapshot["summary"]


def build_today_summary():
    """Aggregate only today's usage records for the menu bar, not the full dashboard."""
    today = time.strftime("%Y-%m-%d")
    tokens = 0
    spend = 0.0
    with _refresh_lock:
        with _lock:
            items = list(_state["files"].items())
        items += _peer_items()
        for agg in _with_unlogged(_one_per_conversation(items)):
            source = agg["source"]
            has_logged_cost = ((source == "opencode" and str(agg.get("path", "")).endswith(".db"))
                               or source == "openclaw")
            for _, bucket in _record_buckets(agg):
                for key, row in bucket.items():
                    date, model = key.split("\t", 1)
                    if date != today:
                        continue
                    priced = _priced_usage(source, model, date, row, has_logged_cost)
                    tokens += sum(int(priced.get(field) or 0) for field in ("in", "out", "cr", "cc"))
                    spend += float(priced.get("cost") or 0)
    return {"date": today, "tokens": tokens, "spend": round(spend, 2)}


def build_editor_snapshot(query):
    """Read only this machine's retained aggregates under the parser lock."""
    ES.parse_query(query)
    with _refresh_lock:
        with _lock:
            items = list(_state["files"].items())
        local, aliases, alias_error = _local_id(), {}, False
        preferences, project_error = _project_preferences()
        # An already-open editor may still send the previous workspace root.
        # Apply the same explicit relocation to both sides of workspace matching.
        query = urllib.parse.urlencode([
            (key, N.relocated_project_path(value, preferences) if key == "root" else value)
            for key, value in urllib.parse.parse_qsl(query, keep_blank_values=True)
        ])
        items = N.project_items(items, local, preferences)
        try:
            names = SN.display_names()
        except ValueError:
            names, alias_error = {}, True
        for path, agg in items if names else ():
            if str(path).startswith("peer:") or agg.get("_device") not in (None, "", local):
                continue
            for session in agg.get("sessions", []):
                if not SN.display_scope(agg.get("source"), agg.get("path", ""),
                                        bool(session.get("subagent") or agg.get("subagent"))):
                    continue
                native_id = SN.identity(agg, session)
                if not native_id:
                    continue
                alias = SN.display_name(names, local, agg.get("source"), agg.get("path", ""), native_id)
                if alias:
                    aliases[(agg.get("path", ""), native_id)] = alias
        result = ES.build_snapshot(items, local, query, refresh_sync()["revision"],
                                   price_usage=_priced_usage,
                                   deduplicate=lambda pairs: _with_unlogged(_one_per_conversation(pairs)),
                                   identity=SN.identity, claude_parent_key=_claude_parent_key,
                                   display_aliases=aliases)
        if alias_error:
            result["limitations"].append("Saved session display names could not be read; recorded titles are shown.")
        if project_error:
            result["limitations"].append(project_error)
        return result


def _sum_usage(target, row):
    for field in _zero():
        target[field] = target.get(field, 0) + row.get(field, 0)
    for field in P._LONG_FIELDS + ("asst",):
        key = "lc_" + field
        if key in row:
            target[key] = target.get(key, 0) + row[key]


def _priced_usage(source, model, date, row, logged):
    out = {k: row.get(k, 0) for k in _zero()}
    out["cost"] = (0.0 if model == "(user)" else _cost(
        source, model, out["in"], out["out"], out["cr"], out["cc5"], out["cc1"],
        out["cc"], date, logged_cost=row.get("cost", 0) if logged else None, ws=out["ws"],
        long_context=P._long_values(row)))
    for field in P._LONG_FIELDS + ("asst",):
        key = "lc_" + field
        if key in row: out[key] = row[key]
    return out


def _recorded_only(bucket):
    """A bucket without the estimates _with_unlogged() added; rows that were only that are gone."""
    out = {}
    for key, row in bucket.items():
        if "est" in row:
            row = {k: v - row["est"].get(k, 0) if k in row["est"] else v for k, v in row.items() if k != "est"}
            if not any(row.get(k) for k in _zero()):
                continue
        out[key] = row
    return out


def _record_buckets(agg):
    sessions = agg.get("sessions", [])
    if sessions and all("records" in s for s in sessions):
        return [(s.get("project") or agg.get("project") or "(unknown)", s["records"])
                for s in sessions]
    return [(agg.get("project") or "(unknown)", agg.get("records", {}))]


_AG_USAGE_FIELDS = frozenset(("input_output", "cache_read", "cache_write", "reasoning", "response_output"))
_AG_USAGE_STATES = frozenset(("recorded", "partial", "unavailable"))


def _ag_availability(value):
    if not isinstance(value, dict):
        return {}
    return {field: state for field, state in value.items()
            if field in _AG_USAGE_FIELDS and isinstance(state, str) and state in _AG_USAGE_STATES}


def _ag_record_availability(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for key, fields in list(value.items())[:20_000]:
        if not isinstance(key, str) or "\t" not in key:
            continue
        day, model = key.split("\t", 1)
        if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or P._from_iso(day) is None
                or not model or len(model) > 160 or "\t" in model):
            continue
        safe = _ag_availability(fields)
        if safe:
            result[key] = safe
    return result


def _ag_combine_status(values):
    states = [value for value in values if isinstance(value, str) and value in _AG_USAGE_STATES]
    if not states:
        return None
    return states[0] if all(state == states[0] for state in states) else "partial"


def _ag_export_session(session):
    if not isinstance(session, dict):
        return None
    out = {key: session[key] for key in _ANTIGRAVITY_SESSION_EXPORT_KEYS if key in session}
    if "usage_availability" in out:
        safe_availability = _ag_availability(out["usage_availability"])
        if safe_availability:
            out["usage_availability"] = safe_availability
        else:
            out.pop("usage_availability", None)
    if "record_availability" in out:
        safe_record_availability = _ag_record_availability(out["record_availability"])
        if safe_record_availability:
            out["record_availability"] = safe_record_availability
        else:
            out.pop("record_availability", None)
    for field in ("usage_status", "model_status", "detail_status"):
        if field in out and (not isinstance(out[field], str) or out[field] not in _AG_USAGE_STATES):
            out.pop(field, None)
    for field in ("in", "out", "cr", "cc", "reason", "response_out", "req", "asst", "user", "tools",
                  "user_messages", "assistant_messages", "tool_calls", "subagent_requests"):
        value = out.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 10**15:
            out.pop(field, None)
    active = out.get("active")
    if (not isinstance(active, (int, float)) or isinstance(active, bool)
            or not 0 <= active <= 10**15):
        out.pop("active", None)
    if (not isinstance(out.get("effort"), str)
            or out.get("effort") not in ("low", "medium", "high", "xhigh", "max")):
        out.pop("effort", None)
    reasoning = out.get("reasoning_effort")
    if isinstance(reasoning, dict):
        safe_days = {}
        days = reasoning.get("days") if isinstance(reasoning.get("days"), dict) else {}
        for key, row in list(days.items())[:20_000]:
            if (not isinstance(key, str) or "\t" not in key or not isinstance(row, dict)):
                continue
            day, model = key.split("\t", 1)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or P._from_iso(day) is None or not model or len(model) > 160:
                continue
            levels = row.get("levels") if isinstance(row.get("levels"), dict) else {}
            safe_levels = {level: count for level, count in levels.items()
                           if level in ("low", "medium", "high", "xhigh", "max")
                           and isinstance(count, int) and not isinstance(count, bool) and 0 <= count <= 10**9}
            unrecorded = row.get("unrecorded")
            safe_unrecorded = unrecorded if isinstance(unrecorded, int) and not isinstance(unrecorded, bool) and 0 <= unrecorded <= 10**9 else 0
            if safe_levels or safe_unrecorded:
                safe_days[key] = {"levels": safe_levels, "unrecorded": safe_unrecorded}
        out["reasoning_effort"] = {"version": 1, "days": safe_days}
    elif "reasoning_effort" in out:
        out.pop("reasoning_effort", None)
    if "efforts" in out:
        efforts = out.get("efforts")
        if isinstance(efforts, list):
            out["efforts"] = [level for level in efforts[:6]
                               if isinstance(level, str)
                               and level in ("low", "medium", "high", "xhigh", "max", "unrecorded")]
        else:
            out.pop("efforts", None)
    return out


def _ag_export_summary(value):
    if not isinstance(value, dict):
        return {}
    out = {}
    for field in ("usage_status", "model_status", "detail_status"):
        if isinstance(value.get(field), str) and value.get(field) in _AG_USAGE_STATES:
            out[field] = value[field]
    availability = _ag_availability(value.get("usage_availability"))
    if availability:
        out["usage_availability"] = availability
    record_availability = _ag_record_availability(value.get("record_availability"))
    if record_availability:
        out["record_availability"] = record_availability
    for field in ("subagent_requests", "response_out"):
        number = value.get(field)
        if isinstance(number, int) and not isinstance(number, bool) and 0 <= number <= 10**15:
            out[field] = number
    counter_fields = {
        "undated_usage": ("in", "out", "cr", "cc", "reason", "response_out", "req"),
        "unknown_model_usage": ("in", "out", "cr", "cc", "reason", "response_out"),
    }
    for field, allowed in counter_fields.items():
        counters = value.get(field)
        if not isinstance(counters, dict):
            continue
        safe = {}
        for name in allowed:
            number = counters.get(name)
            if isinstance(number, int) and not isinstance(number, bool) and 0 <= number <= 10**15:
                safe[name] = number
        if safe:
            out[field] = safe
    return out


def _priced_days(bucket, source, logged):
    days, models = {}, {}
    for key, row in bucket.items():
        date, model = key.split("\t", 1)
        priced = _priced_usage(source, model, date, row, logged)
        _sum_usage(days.setdefault(date, _zero()), priced)
        _sum_usage(models.setdefault(model, {}).setdefault(date, _zero()), priced)
    return days, models


def _day_vectors(days):
    fields = ("cost", "in", "out", "cr", "cc", "asst", "user", "tools", "prem", "active",
              "req", "cc5", "cc1", "reason", "ws")
    return {d: [round(row.get(k, 0), 6) for k in fields] for d, row in sorted(days.items())}


def _copilot_child_sessions(parent):
    """Sessions-view breakdowns only: never add inclusive child usage to analytics."""
    sdk = parent.get("copilot_sdk")
    native_id = parent.get("rename_id")
    if parent.get("source") != "copilot" or parent.get("subagent") or not isinstance(sdk, dict) or not isinstance(native_id, str) or not native_id:
        return []
    agents = sdk.get("agents")
    if not isinstance(agents, list):
        return []
    result, seen = [], set()
    for agent in agents:
        if not isinstance(agent, dict):
            continue
        aid = agent.get("id")
        if not isinstance(aid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", aid) or aid in seen:
            continue
        seen.add(aid)
        raw_bucket = agent.get("records") or {}
        if not isinstance(raw_bucket, dict):
            continue
        bucket = {}
        for key, row in raw_bucket.items():
            if not isinstance(key, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}\t[^\t]{1,160}", key) or not isinstance(row, dict):
                continue
            if P._from_iso(key.split("\t", 1)[0]) is None:
                continue
            counts = {field: row[field] for field in ("in", "out", "cr", "cc", "cc5", "cc1", "reason") if field in row}
            if counts and all(isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 2**53 - 1 for n in counts.values()):
                bucket[key] = counts
        days, models = _priced_days(bucket, "copilot", False)
        status = agent.get("usage_status")
        if status not in ("recorded", "partial", "unavailable"):
            status = "unavailable"
        fields = sorted({key for row in bucket.values() if isinstance(row, dict)
                         for key in ("in", "out", "cr", "cc", "reason") if key in row})
        child = {key: parent[key] for key in ("source", "project", "ide", "device", "archived", "branch", "entry", "cliver") if key in parent}
        child.update(id=aid[:8], rename_id=native_id + "/agent/" + aid,
            rename_available=False, rename_reason="Copilot subagent names are read-only source metadata.",
            title=agent.get("title") if isinstance(agent.get("title"), str) else "Copilot subagent",
            model=agent.get("model") if isinstance(agent.get("model"), str) else "Unknown",
            start=ST._timestamp(agent.get("start")), end=ST._timestamp(agent.get("end")), subagent=True, usage_in_parent=True,
            subagent_parent={"id": native_id, "title": parent.get("title") or parent.get("project") or native_id,
                             "source": "copilot", "device": parent["device"]},
            days=_day_vectors(days), model_days={model: _day_vectors(rows) for model, rows in models.items()},
            activity_dates=[d for d in agent.get("activity_dates", []) if isinstance(d, str)] if isinstance(agent.get("activity_dates"), list) else [],
            compactions=[e for e in agent.get("compactions", []) if isinstance(e, dict) and isinstance(e.get("date"), str)] if isinstance(agent.get("compactions"), list) else [],
            copilot_sdk={"usage_status": status, "recorded_fields": fields},
            detail_limited=status != "recorded")
        child["exact_days"] = child["days"] if status == "recorded" else {}
        child["exact_model_days"] = child["model_days"] if status == "recorded" else {}
        result.append(child)
    return result


def _model_history(model):
    base = model[:-len(P.US_SUFFIX)] if model.endswith(P.US_SUFFIX) else model
    if base.endswith(P.FAST_SUFFIX):
        return ()
    return P.PRICE_HISTORY.get(P._canonicalize(base), ())


def _claude_parent_key(path, child=False):
    """Recognize Claude's own parent/child transcript layout without disk reads.

    The parent UUID and project-root prefix must both agree. Workflow children
    use the same session directory as the older direct agent-*.jsonl files.
    Unknown layouts remain unassociated; titles and activity dates are not IDs.
    """
    if not isinstance(path, str):
        return None
    path = path.replace("\\", "/")
    if "\0" in path or any(part in (".", "..") for part in path.split("/")):
        return None
    uuid = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
    if child:
        match = re.fullmatch(
            rf"(.+)/({uuid})/(subagents/(?:workflows/wf_[A-Za-z0-9_-]+/)?"
            r"agent-[A-Za-z0-9_-]{1,128}\.jsonl)", path)
    else:
        match = re.fullmatch(rf"(.+)/({uuid})\.jsonl", path)
    if not match:
        return None
    root, parent = match.group(1), match.group(2).lower()
    # Copied Windows paths may differ in drive/directory case as well as slash.
    windows = bool(re.match(r"^[A-Za-z]:/", root) or root.startswith("//"))
    if windows:
        root = root.casefold()
    key = (root, parent)
    if child:
        identity = match.group(3)
        return key, identity.casefold() if windows else identity
    return key


def _claude_child_transcript_counts(files, local):
    """Positive-only, whole-session evidence derived from retained aggregates.

    Each full relative transcript identity counts once within its parent/device,
    including archives and shared copies. Workflow names are part of that ID:
    short agent basenames may be reused. This never changes usage accounting.
    """
    children = {}
    for agg in files:
        if agg.get("source") != "claude" or not agg.get("subagent"):
            continue
        recognized = _claude_parent_key(agg.get("path"), child=True)
        if recognized is None:
            continue
        parent, identity = recognized
        key = (agg.get("_device") or local, parent)
        children.setdefault(key, set()).add(identity)
    return {key: len(identities) for key, identities in children.items()}


def _claude_parent_descriptors(files, local):
    """Resolve only one retained parent in the child's exact source namespace."""
    candidates = {}
    for agg in files:
        if agg.get("source") != "claude" or agg.get("subagent"):
            continue
        parent = _claude_parent_key(agg.get("path"))
        sessions = agg.get("sessions") or []
        if parent is None or len(sessions) != 1 or sessions[0].get("subagent"):
            continue
        device = agg.get("_device") or local
        session = sessions[0]
        title = session.get("title") or session.get("project") or parent[1]
        if not isinstance(title, str):
            title = parent[1]
        candidates.setdefault((device, parent), []).append({
            "id": parent[1], "title": title, "source": "claude", "device": device})
    return {key: values[0] for key, values in candidates.items() if len(values) == 1}


def _project_preferences():
    try:
        return N.project_preferences(), None
    except ValueError as error:
        sys.stderr.write("[projects] " + str(error) + "\n")
        return {"version": 1, "aliases": {}, "roots": {}}, str(error)


def _build_payload_locked():
    try:
        display_names, display_name_error = SN.display_names(), ""
    except ValueError as error:
        display_names, display_name_error = {}, str(error)
    records = {}      # (date, source, model, project, ide, device) -> aggregates
    record_quality = {}  # Antigravity's per-date/model availability survives payload aggregation
    tools = {}        # (date, source, name, device) -> count
    projects = {}     # (project, source) -> {tokens, msgs, sessions, cost}
    hourly = {}       # (date, hour, source, device) -> {tokens, msgs}
    sessions = []
    session_children = []  # inclusive SDK breakdowns, used only by the Sessions view
    skills = {}       # (date, skill, device) -> tokens/cost
    ctxb = {}         # (date, bucket, source, device) -> tokens/requests
    model_meta = {}   # model -> vendor
    ai_lines = {}     # (date, device) -> Cursor's suggested/accepted line counts
    activity = {}     # (date, source, model, category, project, ide, device) -> turn counts + cost
    mcp_inv = {}      # server -> set of tool names Claude Code offered
    mcp_loaded = {}   # (date, server, project) -> sessions it was offered in
    mcp_calls = {}    # (date, source, server, project) -> calls + distinct tool names
    reads = {}        # (date, source, project, device) -> [reads, re-reads, junk, re-read tok, junk tok]
    used_ext = {}     # (date, kind, name) -> uses of an installed skill / agent
    cwds = {}         # (source family, cwd) -> first day Claude Code there read AGENTS.md
    undecoded = 0     # OpenClaw events stored compressed that couldn't be read here

    with _lock:
        items = list(_state["files"].items())
    local = _local_id()
    preferences, project_error = _project_preferences()
    # a connected device's aggregates join the loop under its own id; everything
    # below is keyed by device the same way it is by IDE
    items += _peer_items()
    items = N.project_items(items, local, preferences)
    files = _with_unlogged(_one_per_conversation(items))
    claude_children = _claude_child_transcript_counts(files, local)
    claude_parents = _claude_parent_descriptors(files, local)

    for agg in files:
        source = agg["source"]
        ag_summary = agg.get("antigravity") if source == "antigravity" and isinstance(agg.get("antigravity"), dict) else {}
        ag_record_availability = _ag_record_availability(ag_summary.get("record_availability")) if source == "antigravity" else {}
        ag_usage_availability = _ag_availability(ag_summary.get("usage_availability")) if source == "antigravity" else {}
        ag_usage_status = ag_summary.get("usage_status") if source == "antigravity" else None
        # A connected device's copy is usage only. Its setup (instruction files, MCP
        # config, installed skills) lives on ITS disk, so the Optimize setup checks,
        # which read this machine's, skip it.
        device = agg.get("_device") or local
        remote = device != local
        # Only the SQLite store records a real per-message cost. The older
        # opencode JSON layout logs none, so its records carry a placeholder
        # 0.0 that must NOT be mistaken for "this was free".
        has_logged_cost = ((source == "opencode" and str(agg.get("path", "")).endswith(".db"))
                           or source == "openclaw")
        project = agg.get("project") or "(unknown)"
        # One IDE per file for every source (Copilot's is the editor whose storage
        # it came from; Claude/Codex stamp an entrypoint; the rest run in exactly
        # one place), so it is resolved here rather than per record.
        # the exporting device resolved its own IDE (Codex's editor lookup reads that
        # machine's editor storage, not this one's)
        ide = P.ide_label(agg["ide"]) if remote and agg.get("ide") else P._ide_of(source, agg)
        for row_project, bucket in _record_buckets(agg):
            pr = projects.setdefault((row_project, source),
                                    {"tokens": 0, "msgs": 0, "sessions": 0, "cost": 0.0})
            for key, r in bucket.items():
                date, model = key.split("\t", 1)
                priced = _priced_usage(source, model, date, r, has_logged_cost)
                rk = (date, source, model, row_project, ide, device)
                slot = records.setdefault(rk, _zero())
                _sum_usage(slot, priced)
                if source == "antigravity":
                    availability = ag_record_availability.get(key) or ag_usage_availability
                    record_status = (_ag_combine_status(list(availability.values()))
                                     if key in ag_record_availability else ag_usage_status)
                    quality = record_quality.setdefault(rk, {"status": [], "fields": {}})
                    if isinstance(record_status, str) and record_status in _AG_USAGE_STATES:
                        quality["status"].append(record_status)
                    for field, status in availability.items():
                        quality["fields"].setdefault(field, []).append(status)
                elif source == "cursor":
                    # Cursor's one SQLite store can contain many independent
                    # composer sessions. Preserve only quality recorded on this
                    # dated model row; there is no meaningful store-wide status.
                    record_status = r.get("usage_status")
                    availability = _ag_availability(r.get("usage_availability"))
                    quality = record_quality.setdefault(rk, {"status": [], "fields": {}})
                    if isinstance(record_status, str) and record_status in _AG_USAGE_STATES:
                        quality["status"].append(record_status)
                    for field, status in availability.items():
                        quality["fields"].setdefault(field, []).append(status)
                if "exact" in r:
                    exact = slot.setdefault("exact", _zero())
                    _sum_usage(exact, _priced_usage(source, model, date, r["exact"], False))
                if "est" in r:
                    est = slot.setdefault("est", _zero())
                    _sum_usage(est, _priced_usage(source, model, date, r["est"], False))
                model_meta[model] = P.vendor_of(model)
                tokens = sum(r.get(k, 0) for k in ("in", "out", "cr", "cc"))
                pr["tokens"] += tokens; pr["msgs"] += r.get("asst", 0)
                pr["cost"] += priced["cost"]
        for ak, v in P.activity_of(agg).items():
            date, model, cat = ak.split("\t")
            e = activity.setdefault((date, source, model, cat, project, ide, device),
                                    {"turns": 0, "edits": 0, "oneshot": 0, "retries": 0,
                                     "tok": 0, "cost": 0.0, "edit_cost": 0.0, "retry_cost": 0.0})
            for f in ("turns", "edits", "oneshot", "retries"):
                e[f] += v.get(f, 0)
            e["tok"] += v.get("in", 0) + v.get("out", 0) + v.get("cr", 0) + v.get("cc5", 0) + v.get("cc1", 0)
            e["cost"] += _cost(source, model, v.get("in", 0), v.get("out", 0), v.get("cr", 0),
                               v.get("cc5", 0), v.get("cc1", 0), 0, date, ws=v.get("ws", 0),
                               long_context=P._long_values(v))
            if v.get("ein") or v.get("eout"):
                e["edit_cost"] += _cost(source, model, v.get("ein", 0), v.get("eout", 0),
                                        v.get("ecr", 0), v.get("ecc5", 0), v.get("ecc1", 0), 0,
                                        date, ws=v.get("ews", 0), long_context=P._long_values(v, "e"))
            if v.get("rin") or v.get("rout"):
                e["retry_cost"] += _cost(source, model, v.get("rin", 0), v.get("rout", 0),
                                         v.get("rcr", 0), v.get("rcc5", 0), v.get("rcc1", 0), 0,
                                         date, ws=v.get("rws", 0), long_context=P._long_values(v, "r"))
        if not agg.get("subagent") and not remote:
            for server, e in (agg.get("mcp_offered") or {}).items():
                mcp_inv.setdefault(server, set()).update(e.get("tools") or ())
                k = (e.get("d") or "", server, project)
                mcp_loaded[k] = mcp_loaded.get(k, 0) + 1
        for tk, c in agg.get("tools", {}).items():
            date, _, name = tk.partition("\t")
            if name.startswith("mcp__") and not remote:
                k = (date, source, name[5:].split("__", 1)[0], project)
                call = mcp_calls.setdefault(k, {"calls": 0, "tools": set()})
                call["calls"] += c
                call["tools"].add(name)
        for date, e in (agg.get("reads") or {}).items():
            slot = reads.setdefault((date, source, project, device), [0, 0, 0, 0, 0])
            for i, v in enumerate(e[:5]):
                slot[i] += v
        for k, c in (agg.get("used_ext") or {}).items():
            if remote:                        # measured against THIS machine's installs
                break
            date, kind, name = (k.split("\t") + ["", "", ""])[:3]
            used_ext[(date, kind, name)] = used_ext.get((date, kind, name), 0) + c
        if source == "openclaw" and not remote:
            undecoded += int((agg.get("state") or {}).get("undecoded") or 0)
        if (agg.get("cwd") and source in ("claude", "claude-desktop", "codex")
                and not agg.get("archived") and not remote):
            ck = ("codex" if source == "codex" else "claude", agg["cwd"])
            # when Claude Code started reading AGENTS.md here. A file keeps only its
            # newest version, so take its LAST day: `since` can start late, never early
            since = ((agg.get("last_ts") or "")[:10] or None
                     if ck[0] == "claude" and _ver_tuple(agg.get("cliver")) >= CLAUDE_AGENTS_MD_SINCE
                     else None)
            prev = cwds.get(ck)
            cwds[ck] = min(prev, since) if prev and since else (prev or since)
        for sk, v in agg.get("skills", {}).items():
            date, _, name = sk.partition("\t")
            if not name:
                continue
            e = skills.setdefault((date, name, device), {"tok": 0, "asst": 0, "cost": 0.0})
            e["tok"] += v.get("tok", 0)
            e["asst"] += v.get("asst", 0)
            # Retain the older dominant-model approximation for other models;
            # Haiku's request-tier contributions carry their own model/rates.
            haiku = v.get("haiku_usage", {})
            remaining = {f: max(0, v.get(f, 0) - sum(h.get(f, 0) for h in haiku.values()))
                         for f in ("in", "out", "cr")}
            remaining["cc"] = max(0, v.get("cc", 0) - sum(h.get("cc5", 0) + h.get("cc1", 0) for h in haiku.values()))
            e["cost"] += _cost(source, agg.get("state", {}).get("dom_model") or "Unknown",
                               remaining["in"], remaining["out"], remaining["cr"], remaining["cc"], 0, 0, date)
            for model, h in haiku.items():
                e["cost"] += _cost(source, model, h.get("in", 0), h.get("out", 0), h.get("cr", 0),
                    h.get("cc5", 0), h.get("cc1", 0), 0, date, long_context=P._long_values(h))
        for ck, v in agg.get("ctx", {}).items():
            date, _, b = ck.partition("\t")
            if not b:
                continue
            e = ctxb.setdefault((date, b, source, device), {"tok": 0, "n": 0})
            e["tok"] += v.get("tok", 0)
            e["n"] += v.get("n", 0)
        for tk, c in agg.get("tools", {}).items():
            date, _, name = tk.partition("\t")
            if not name:                      # pre-v16 cache shape — skip
                continue
            k = (date, source, name, device)
            tools[k] = tools.get(k, 0) + c
        for hk, v in agg.get("hourly", {}).items():
            date, _, hour = hk.partition("\t")
            if not hour:                      # pre-v16 cache shape — skip
                continue
            slot = hourly.setdefault((date, int(hour), source, device), {"tokens": 0, "msgs": 0})
            slot["tokens"] += v["tokens"]; slot["msgs"] += v["msgs"]
        for session in agg.get("sessions", []):
            if _did_something(session):
                pk = (session.get("project") or project, source)
                pr = projects.setdefault(pk, {"tokens": 0, "msgs": 0, "sessions": 0, "cost": 0.0})
                pr["sessions"] += 1
        for day, v in (agg.get("state", {}).get("ai_lines") or {}).items():
            slot = ai_lines.setdefault((day, device), {"tab_suggested": 0, "tab_accepted": 0,
                                             "composer_suggested": 0, "composer_accepted": 0})
            for f in slot:
                slot[f] += v.get(f, 0)
        # Model-specific contributions price before rolling into session days.
        # Archived older stores can lack this detail; never copy a whole DB's
        # daily totals into each session to fill that gap.
        for session in agg.get("sessions", []):
            s2 = dict(session)
            s2["source"] = source
            if s2.get("ide"):
                # stored when the log was last read, maybe before its entrypoint had a label
                s2["ide"] = P.ide_label(s2["ide"])
            if source == "antigravity":
                # Workspace identity remains local for editor-scope matching only.
                s2.pop("cwd", None)
                for field in ("usage_status", "model_status", "detail_status"):
                    value = s2.get(field, ag_summary.get(field))
                    if isinstance(value, str) and value in _AG_USAGE_STATES:
                        s2[field] = value
                    else:
                        s2.pop(field, None)
                availability = _ag_availability(s2.get("usage_availability") or ag_usage_availability)
                if availability:
                    s2["usage_availability"] = availability
                else:
                    s2.pop("usage_availability", None)
                record_availability = _ag_record_availability(
                    s2.get("record_availability") or ag_summary.get("record_availability"))
                if record_availability:
                    s2["record_availability"] = record_availability
                else:
                    s2.pop("record_availability", None)
                s2.pop("subagents_started", None)
                count = s2.get("subagent_requests", ag_summary.get("subagent_requests"))
                if isinstance(count, int) and not isinstance(count, bool) and 0 <= count <= 10**15:
                    s2["subagent_requests"] = count
                else:
                    s2.pop("subagent_requests", None)
            elif source == "cursor":
                for field in ("usage_status", "model_status", "detail_status",
                              "requested_model_status", "response_model_status"):
                    status = s2.get(field)
                    if not isinstance(status, str) or status not in _AG_USAGE_STATES:
                        s2.pop(field, None)
                for field in ("current_model",):
                    value = _cursor_export_text(s2.get(field), 160)
                    if value:
                        s2[field] = value
                    else:
                        s2.pop(field, None)
                requested_models = s2.get("requested_models")
                if isinstance(requested_models, list):
                    s2["requested_models"] = list(dict.fromkeys(
                        value for raw in requested_models[:6]
                        if (value := _cursor_export_text(raw, 160))))
                else:
                    s2.pop("requested_models", None)
                context_tokens = _cursor_export_number(s2.get("current_context_tokens"))
                if context_tokens is None:
                    s2.pop("current_context_tokens", None)
                else:
                    s2["current_context_tokens"] = int(context_tokens)
                context_limit = _cursor_export_number(s2.get("current_context_limit"))
                if context_limit is None:
                    s2.pop("current_context_limit", None)
                else:
                    s2["current_context_limit"] = int(context_limit)
                context_percent = s2.get("current_context_percent")
                safe_context_percent = _cursor_export_number(context_percent)
                if safe_context_percent is None or safe_context_percent > 100:
                    s2.pop("current_context_percent", None)
                else:
                    s2["current_context_percent"] = safe_context_percent
                context_asof = s2.get("current_context_asof")
                if not isinstance(context_asof, str) or len(context_asof) > 80 or P._from_iso(context_asof) is None:
                    s2.pop("current_context_asof", None)
                availability = _ag_availability(s2.get("usage_availability"))
                if availability:
                    s2["usage_availability"] = availability
                else:
                    s2.pop("usage_availability", None)
                record_availability = _ag_record_availability(s2.get("record_availability"))
                if record_availability:
                    s2["record_availability"] = record_availability
                else:
                    s2.pop("record_availability", None)
                undated_usage = _cursor_export_undated_usage(s2.get("undated_usage"))
                if undated_usage:
                    s2["undated_usage"] = undated_usage
                else:
                    s2.pop("undated_usage", None)
            bucket = session.get("records")
            if bucket is None and len(agg.get("sessions", [])) == 1:
                bucket = agg.get("records", {})
            if bucket is not None:
                days, model_days = _priced_days(bucket, source, has_logged_cost)
                s2["model_days"] = {m: _day_vectors(ds) for m, ds in model_days.items()}
                if source == "copilot" or any("est" in r for r in bucket.values()):
                    exact = ({k: r["exact"] for k, r in bucket.items() if "exact" in r}
                             if source == "copilot" else _recorded_only(bucket))
                    exact_days, exact_models = _priced_days(exact, source, False)
                    s2["exact_days"] = _day_vectors(exact_days)
                    s2["exact_model_days"] = {m: _day_vectors(ds) for m, ds in exact_models.items()}
            else:
                own = session.get("days")
                days = {}
                if own:
                    for date, r in own.items():
                        days[date] = _priced_usage(source, session["model"], date, r, has_logged_cost)
                s2["detail_limited"] = True
            s2["days"] = _day_vectors(days) if days or bucket is not None else None
            # A session deleted inside its tool is kept like a pruned log.
            s2["archived"] = bool(agg.get("archived") or session.get("retained"))
            s2["subagent"] = (session.get("subagent") is True if source == "antigravity"
                               else bool(session.get("subagent")))
            s2["device"] = device
            if source == "claude" and not s2["subagent"]:
                parent = _claude_parent_key(agg.get("path"))
                child_count = claude_children.get((device, parent))
                if child_count:
                    # Absence means no known association, never proof of zero.
                    # Keep this separate from source spawn counts/inline usage.
                    s2["subagent_children"] = child_count
            elif source == "claude" and agg.get("subagent"):
                recognized = _claude_parent_key(agg.get("path"), child=True)
                parent = claude_parents.get((device, recognized[0])) if recognized else None
                if parent:
                    s2["subagent_parent"] = dict(parent)
            if not remote and source in ("codex", "claude"):
                s2["account_metadata"] = A.session_metadata(agg)
            available, reason = SN.availability(source, agg.get("path", ""), remote)
            s2["rename_id"] = _session_identity(agg, session)
            subagent = bool(session.get("subagent"))
            if SN.display_scope(source, agg.get("path", ""), subagent):
                # Claude subagents and tools whose own title can't be edited safely are
                # named in AgentTelemetry only; their source files are never written.
                available, reason = SN.display_availability(source, agg.get("path", ""), subagent, remote)
                if not remote:
                    s2["rename_scope"] = "display"
                    if display_name_error:
                        available, reason = False, display_name_error
                    alias = SN.display_name(display_names, device, source, agg.get("path", ""), s2["rename_id"])
                    if alias:
                        s2["original_title"] = session.get("title") or session.get("project") or s2["rename_id"]
                        s2["title"] = alias
                        s2["display_alias"] = True
            if not s2["rename_id"]:
                available, reason = False, "The full native session identity is unavailable."
            if session.get("retained"):
                available, reason = False, "This session was deleted in its tool. Its telemetry is preserved."
            s2["rename_available"], s2["rename_reason"] = available, reason
            s2["cost"] = (sum(d["cost"] for d in days.values()) if days else
                          _priced_usage(source, session["model"],
                                        (session.get("end") or session.get("start") or "")[:10],
                                        session, has_logged_cost)["cost"])
            sessions.append(s2)
            session_children.extend(_copilot_child_sessions(s2))

    # Parent resolution uses full source IDs and the exporting device, never a
    # title, project label, shared root-session ID or eight-character table ID.
    parent_candidates = {}
    for session in sessions:
        identity = session.get("rename_id")
        if session.get("source") in ("codex", "antigravity") and isinstance(identity, str) and re.fullmatch(
                r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", identity):
            key = (session["device"], session["source"], identity.lower())
            parent_candidates.setdefault(key, []).append(session)
        elif (session.get("source") == "cursor" and isinstance(identity, str)
              and 0 < len(identity) <= 512):
            # Composer IDs are opaque and are never shortened or normalized.
            key = (session["device"], "cursor", identity)
            parent_candidates.setdefault(key, []).append(session)
    antigravity_child_ids = {}
    for session in sessions:
        parent_id = session.get("parent_id")
        source = session.get("source")
        if source == "antigravity":
            # Only a recorded subagent role plus its explicit immediate parent
            # link can establish this relationship. root_id is not a substitute.
            if session.get("subagent") is not True or not isinstance(parent_id, str):
                continue
        elif source == "cursor":
            # The parser sets parent_id only when a native composer child list
            # explicitly names this composer. Never infer from titles/models.
            if session.get("subagent") is not True or not isinstance(parent_id, str):
                continue
        elif source != "codex" or not session.get("subagent") or not isinstance(parent_id, str):
            continue
        key_id = parent_id.lower() if source == "antigravity" else parent_id
        candidates = parent_candidates.get((session["device"], source, key_id), [])
        if len(candidates) == 1 and candidates[0] is not session:
            parent = candidates[0]
            session["subagent_parent"] = {
                "id": parent["rename_id"], "title": parent.get("title") or parent.get("project") or parent_id,
                "source": source, "device": parent["device"]}
            if source == "antigravity":
                child_id = session.get("rename_id")
                parent_identity = parent.get("rename_id")
                if (isinstance(child_id, str) and _UUID.fullmatch(child_id)
                        and isinstance(parent_identity, str) and _UUID.fullmatch(parent_identity)):
                    key = (session["device"], parent_identity)
                    antigravity_child_ids.setdefault(key, set()).add(child_id)

    # Child transcript counts come from distinct retained conversation DBs.
    # Keep them separate from typed InvokeSubagent request evidence.
    for session in sessions:
        if session.get("source") != "antigravity":
            continue
        identity = session.get("rename_id")
        if not isinstance(identity, str) or not _UUID.fullmatch(identity):
            continue
        child_ids = antigravity_child_ids.get((session["device"], identity), set())
        if child_ids:
            session["subagent_children"] = len(child_ids)

    rec_list = []
    for (date, source, model, project, ide, device), v in records.items():
        item = {"date": date, "source": source, "model": model,
                "project": project, "ide": ide, "device": device, **v}
        est = item.pop("est", None)
        if est:
            # What "Exact tokens only" shows of a row that holds an estimate; None: nothing.
            exact = {k: round(n - est.get(k, 0), 9) for k, n in v.items() if k != "est"}
            item["exact"] = exact if any(exact.values()) else None
        quality = record_quality.get((date, source, model, project, ide, device))
        if quality:
            status = _ag_combine_status(quality["status"])
            if status:
                item["usage_status"] = status
            availability = {
                field: _ag_combine_status(states)
                for field, states in quality["fields"].items()
            }
            availability = {field: state for field, state in availability.items() if state}
            if availability:
                item["usage_availability"] = availability
        rec_list.append(item)
    rec_list.sort(key=lambda x: (x["date"], x["source"]))

    # keep the payload bounded: the long tail of one-off tool names folds into
    # a single "(other)" row rather than shipping thousands of day rows
    name_tot = {}
    for (d, s, n, dv), c in tools.items():
        name_tot[n] = name_tot.get(n, 0) + c
    keep = set(sorted(name_tot, key=lambda n: -name_tot[n])[:60])
    tl = {}
    for (d, s, n, dv), c in tools.items():
        k = (d, s, n if n in keep else "(other)", dv)
        tl[k] = tl.get(k, 0) + c
    tool_list = [{"date": d, "source": s, "name": n, "device": dv, "count": c}
                 for (d, s, n, dv), c in tl.items()]
    tool_list.sort(key=lambda x: -x["count"])

    proj_list = [{"project": p, "source": s, **v} for (p, s), v in projects.items()]
    proj_list.sort(key=lambda x: -x["tokens"])

    hour_list = [{"date": d, "hour": h, "source": s, "device": dv, **v}
                 for (d, h, s, dv), v in hourly.items()]

    # A session where you typed but never got a reply is still something that
    # happened — `records` counts those user turns, so dropping the session here
    # made the two paths disagree (1,982 prompts vs 1,980).
    sessions = [s for s in sessions if _did_something(s)]
    sessions.sort(key=lambda s: (s.get("end") or ""), reverse=True)

    return {
        "generated_at": time.time(),
        "meta": dict(_meta),
        "cache_error": _cache_error["v"] or _meta.get("cache_error"),
        "project_names_error": project_error,
        "project_aliases": preferences["aliases"],
        "device": dict(DEVICE, id=local),
        # every device in the data: this one first, then each connected one
        "devices": _devices_meta(),
        "version": VERSION,
        "home": P.HOME,        # to show instruction-file paths as ~/...
        "openclaw_undecoded": undecoded,
        # compressed Codex logs the last scan needed a zstd decoder for and had none
        "codex_compressed_unread": int(_meta.get("codex_compressed_unread") or 0),
        "mcp_servers": _mcp_servers(),
        # Real per-1M rates for the models THIS user actually ran, so the client can
        # cost a "what if this had run on X" without any hardcoded model list.
        "prices": {m: list(P.price_of(m)) for m in model_meta},
        "codex_effort": _codex_config()["effort"],
        "skills": [{"date": d, "name": n, "device": dv, **v} for (d, n, dv), v in skills.items()],
        # what each turn was for (Claude Code, Claude Desktop, Codex) — see parser.py ACTIVITY
        "activity": [{"date": d, "source": src, "model": m, "category": c, "project": pj, "ide": i,
                      "device": dv,
                      **{k: (round(x, 6) if isinstance(x, float) else x) for k, x in v.items()}}
                     for (d, src, m, c, pj, i, dv), v in activity.items()],
        "mcp_inventory": {"servers": {sv: {"tools": sorted(t)} for sv, t in mcp_inv.items()},
                          "loaded": [{"date": d, "server": sv, "project": pj, "sessions": n}
                                     for (d, sv, pj), n in sorted(mcp_loaded.items())],
                          "calls": [{"date": d, "source": src, "server": sv, "project": pj,
                                     "calls": v["calls"], "tools": sorted(v["tools"])}
                                    for (d, src, sv, pj), v in sorted(mcp_calls.items())]},
        # reads that added tokens for nothing (Claude Code) — see parser.py READ HYGIENE
        "reads": [{"date": d, "source": src, "project": pj, "device": dv, "reads": v[0], "rereads": v[1],
                   "junk": v[2], "reread_tok": v[3], "junk_tok": v[4]}
                  for (d, src, pj, dv), v in reads.items()],
        # sizes of the CLAUDE.md / AGENTS.md files each request carries
        "context_files": _context_files(cwds),
        "installed": {"items": _installed(cwds),
                      "used": [{"date": d, "kind": k, "name": n, "n": c}
                               for (d, k, n), c in used_ext.items()]},
        "ctx": [{"date": d, "bucket": b, "source": src, "device": dv, **v}
                for (d, b, src, dv), v in ctxb.items()],
        "records": rec_list,
        "tools": tool_list,
        "projects": proj_list,
        "hourly": hour_list,
        "sessions": sessions[:2000],
        "sessions_total": len(sessions),
        "session_children": sorted(session_children, key=lambda s: s.get("end") or "", reverse=True)[:2000],
        "session_children_total": len(session_children),
        "model_vendor": model_meta,
        "ai_lines": [{"date": d, "source": "cursor", "device": dv, **v}
                     for (d, dv), v in sorted(ai_lines.items())],
        "pricing": {k: list(v) for k, v in {**P.PRICING,
                    **{m: P.price_of(m) for m in model_meta}}.items()},
        "pricing_history": {m: [[d, list(P.price_of(m, d))] for d, _ in _model_history(m)]
                            for m in set(P.PRICE_HISTORY) | set(model_meta)},
        "pricing_long_context": {m: list(P.price_of(m, long_context=True))
            for m in set(P.LONG_CONTEXT_PRICING) | set(model_meta)
            if P.price_of(m, long_context=True) != P.price_of(m)},
        "pricing_note": ("Anthropic costs use current list pricing (Fable & Mythos 5.2 $8/$40, "
                         "Fable & Mythos 5/5.1 $10/$50, Opus 5.5 & 5.6 "
                         "$4/$20, Opus 5 & 4.x $5/$25, Sonnet 5, 5.5 & 5.6 $2/$10, Sonnet 4.x "
                         "$3/$15, Haiku 4.5 $1/$5 per Mtok). Haiku 5.5 uses $0.10/$0.50 "
                         "up to 100K prompt tokens and $0.50/$2.50 above 100K, including cache "
                         "reads/writes in each request's threshold; available Claude logs retain "
                         "that split, while older archives/peers and other tools without request "
                         "detail use the short-prompt rate. Cache write is billed at 1.25x (5-min) "
                         "/ 2x (1-hour) input and cache read at 0.1x (0.05x on Opus 5.5/5.6, "
                         "Sonnet 5.6, and Sonnet 5.5 from 2026-10-07, 0.025x on Fable & Mythos "
                         "5.1/5.2); OpenAI/"
                         "Codex/Copilot/Cursor prices are estimates. Codex GPT-5.4/5.5/5.6/6 use "
                         "verified OpenAI list rates (e.g. GPT-6 Sol $2/$10, cached $0.20; GPT-6.1 Sol cached $0.10), each "
                         "day priced at the rate in force then — OpenAI cut GPT-5.6 prices on "
                         "2026-07-30 and 2026-08-21; a >272K-input surcharge is not modeled, so "
                         "heavy-context sessions may be higher. Gemini 4 Argon and Carbon are "
                         "$4 input/$20 output, cached input $0.20 per Mtok, from 2026-12-01 "
                         "($2/$10/$0.10 before); Gemini 4 Hydrogen and Gemini Helium are $1.50/$7.50, cached $0.075; "
                         "Gemini 4 Neon is $3/$15, cached $0.15. "
                         "Other Gemini text models use Standard rates for prompts "
                         "up to 200K tokens. "
                         "Actual "
                         "billing may differ. Claude Code/Desktop & Codex can run on either "
                         "subscription or API billing and the logs don't record which, so $ is "
                         "shown as API-equivalent value (all such usage is included either way). "
                         "Claude Code bills some requests it doesn't log, such as compaction "
                         "summaries; they are estimated from its own running totals once a run "
                         "ends, and \"Exact tokens only\" leaves them out. "
                         "GitHub Copilot uses recorded request token counts when available. "
                         "Copilot SDK/Agent Host reads saved VS Code per-turn model totals and "
                         "SDK shutdown summaries; missing usage is shown as unavailable or partial, "
                         "never estimated from chat length. GLM 5.3 uses Cloudflare Workers AI "
                         "list rates ($1.40 input/$4.40 output/$0.26 cached input per Mtok). "
                         "Meta Muse models use Meta Model API Standard rates (Spark $1.25/$4.25, "
                         "Wonder $4/$20, Ember 1.0 $0.10/$0.50, Spark Contributor $0.10/$0.20); "
                         "Muse Ember 1.1 $0.07/$0.35, shown at that list rate although Meta makes it "
                         "free through 2026-12-15; Ember 1.0 requests over "
                         "200K input tokens may cost more. "
                         "Older chats and requests still in progress are estimated from visible "
                         "message text, excluding hidden context (files, system prompts and tool "
                         "outputs), so those estimates can undercount. Request count and the "
                         "premium-request multiplier are also shown. "
                         "Cursor: messages, tool calls, per-session model, mode and timestamps are "
                         "exact, but it records token counts on only ~2% of messages (it meters usage "
                         "server-side for its request-based plan) — so Cursor tokens/cost here are a "
                         "LOWER BOUND; see Cursor's own dashboard for real usage. Gemini CLI is "
                         "not parsed: its local logs persist no usable prompt/token/model data."),
    }


# ---------------------------------------------------------------------------
# Storage — how much of the drive these interaction logs occupy.
# The per-file aggregates already carry each log's byte size, so the per-tool
# rollup is free; only the "related but unparsed" dirs need a walk, and that is
# cached because it touches multi-GB trees.
# ---------------------------------------------------------------------------
HOME = os.path.expanduser("~")
_extras_cache = {"at": 0.0, "rows": []}
EXTRAS_TTL = 300


def _dir_bytes(path, cap=400000):
    """Recursive size of a directory. Skips symlinks; gives up past `cap` files."""
    total, files, stack, n = 0, 0, [path], 0
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir():
                            stack.append(e.path)
                        else:
                            total += e.stat().st_size
                            files += 1
                            n += 1
                    except OSError:
                        continue
        except OSError:
            continue
        if n > cap:
            break
    return total, files


def _extras():
    """AI-related data on disk that the dashboard does NOT parse into analytics."""
    if time.time() - _extras_cache["at"] < EXTRAS_TTL:
        return _extras_cache["rows"]
    cands = [
        (os.path.join(HOME, ".gemini", "tmp"), "Gemini CLI logs",
         "not parsed — Gemini persists no tokens/model, so this is pure dead weight"),
        (os.path.join(HOME, ".claude", "file-history"), "Claude Code file history",
         "edit snapshots used for undo"),
        (os.path.join(HOME, ".claude", "shell-snapshots"), "Claude Code shell snapshots", ""),
        (os.path.join(HOME, ".claude", "backups"), "Claude Code backups", ""),
        (os.path.join(HOME, ".claude", "cache"), "Claude Code cache", ""),
        (os.path.join(HOME, ".codex", "archived_sessions"), "Codex archived sessions",
         "parsed — counted in Codex above"),
    ]
    rows = []
    for path, label, note in cands:
        if not os.path.isdir(path):
            continue
        b, n = _dir_bytes(path)
        if b:
            rows.append({"label": label, "path": path, "bytes": b, "files": n, "note": note})
    rows.sort(key=lambda r: -r["bytes"])
    _extras_cache.update(at=time.time(), rows=rows)
    return rows


IS_WINDOWS = os.name == "nt"

# What the server actually bound to, filled in by main(). The CSRF guard compares
# the Host header against THIS, never against Host itself — see _csrf_ok.
BIND = {"host": "127.0.0.1", "port": 7878}

# ---------------------------------------------------------------------------
# Settings — lets the dashboard edit the *tool's own* config, not its own.
# Currently just Claude Code's log-retention window (settings.json → cleanupPeriodDays).
# ---------------------------------------------------------------------------
CLAUDE_SETTINGS_PATH = os.path.join(P.HOME, ".claude", "settings.json")
CLAUDE_CLEANUP_DEFAULT = 30


def _read_claude_settings():
    if not os.path.exists(CLAUDE_SETTINGS_PATH):
        return {}
    try:
        with open(CLAUDE_SETTINGS_PATH) as f:
            return json.load(f)
    except Exception:
        return {}


def _write_claude_settings(data):
    """Atomic write with a .bak of whatever was there — this file belongs to Claude
    Code, not to us, so a failed or unwanted edit must be trivially recoverable."""
    d = os.path.dirname(CLAUDE_SETTINGS_PATH)
    os.makedirs(d, exist_ok=True)
    if os.path.exists(CLAUDE_SETTINGS_PATH):
        shutil.copy2(CLAUDE_SETTINGS_PATH, CLAUDE_SETTINGS_PATH + ".bak")
    tmp = CLAUDE_SETTINGS_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, CLAUDE_SETTINGS_PATH)


_mcp_cache = {"at": 0.0, "data": None}


_ctxfile_cache = {"at": 0.0, "key": None, "data": None}


# Claude Code reads a project's AGENTS.md itself from this version on
CLAUDE_AGENTS_MD_SINCE = (2, 1, 277)
CODEX_DOC_MAX_BYTES = 32 * 1024     # Codex's project_doc_max_bytes default


def _ver_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:3])


def _size(path):
    """Size of a regular file, or 0 when there is none."""
    try:
        return os.path.getsize(path) if os.path.isfile(path) else 0
    except OSError as e:
        sys.stderr.write(f"[context files] {path}: {e}\n")
        return 0


def _claude_instruction_mode():
    """Claude Code's "Project instructions" setting (pluginConfigs → agents-md@builtin).
    Only that one key is read from settings.json."""
    try:
        cfg = _read_claude_settings().get("pluginConfigs") or {}
        mode = ((cfg.get("agents-md@builtin") or {}).get("options") or {}).get("instructionFiles")
        return mode if isinstance(mode, str) else "claude-md-or-agents-md"
    except (AttributeError, TypeError):
        return "claude-md-or-agents-md"


def _context_files(cwds):
    """SIZES (never contents) of the instruction files each agent loads at the start of
    every session, following each agent's own documented rules:

    Claude Code — ~/.claude/CLAUDE.md, then CLAUDE.md, CLAUDE.local.md and
    .claude/CLAUDE.md in the working directory and EVERY directory above it. From
    2.1.277 a project with none of those gets its AGENTS.md / .claude/AGENTS.md
    instead (or as well, with the "claude-md-and-agents-md" setting).
    Codex — ~/.codex/AGENTS.override.md, else ~/.codex/AGENTS.md; then from the git
    root DOWN to the working directory, at most one file per directory (the override
    wins), and it stops adding once those total project_doc_max_bytes (32 KiB).

    `bytes` is a file's size, `sent` how much of it goes into the request. `since`
    is the first day the file could have been loaded, when that isn't forever.
    `cwds` is {(source family, cwd): first day with AGENTS.md support, or None}."""
    key = tuple(sorted(cwds.items(), key=lambda kv: kv[0]))
    if (time.time() - _ctxfile_cache["at"] < 60 and _ctxfile_cache["key"] == key
            and _ctxfile_cache["data"] is not None):
        return _ctxfile_cache["data"]
    out, seen = [], set()
    home = os.path.normpath(P.HOME)
    user_claude = os.path.join(home, ".claude", "CLAUDE.md")

    def add(source, project, path, size, sent=None, since=None):
        if size and (source, project, path) not in seen:
            seen.add((source, project, path))
            out.append({"source": source, "project": project, "file": path, "bytes": size,
                        "sent": size if sent is None else sent, "since": since})

    add("claude", "*", user_claude, _size(user_claude))
    codex_home = os.path.join(home, ".codex")
    for n in ("AGENTS.override.md", "AGENTS.md"):      # the first non-empty one
        p = os.path.join(codex_home, n)
        if _size(p):
            add("codex", "*", p, _size(p))
            break
    cfg = ""
    try:
        with open(os.path.join(codex_home, "config.toml"), encoding="utf-8") as f:
            cfg = f.read()
    except OSError:
        pass
    m = re.search(r"^\s*project_doc_max_bytes\s*=\s*(\d+)", cfg, re.M)
    codex_cap = int(m.group(1)) if m else CODEX_DOC_MAX_BYTES
    claude_mode = _claude_instruction_mode()

    for (source, cwd), agents_since in list(key)[:300]:
        d = os.path.normpath(cwd)
        if not os.path.isdir(d):
            continue
        project = P._leaf(cwd) or cwd
        chain = [d]                                     # the dir, then every parent
        while os.path.dirname(chain[-1]) != chain[-1] and len(chain) < 64:
            chain.append(os.path.dirname(chain[-1]))
        if source == "claude":
            if claude_mode == "managed-only":
                continue
            claude_md, agents_md = [], []
            for dd in chain:
                # home and above load for every project under home: one row, "*"
                pj = "*" if home == dd or home.startswith(dd.rstrip(os.sep) + os.sep) else project
                for n in ("CLAUDE.md", "CLAUDE.local.md", os.path.join(".claude", "CLAUDE.md"),
                          "AGENTS.md", os.path.join(".claude", "AGENTS.md")):
                    p = os.path.join(dd, n)
                    if p == user_claude:                # already counted as the user file
                        continue
                    s = _size(p)
                    if s and "AGENTS" in n:             # loads per project, so never "*"
                        agents_md.append((project, p, s))
                    elif s:
                        claude_md.append((pj, p, s))
            for pj, p, s in claude_md:
                add(source, pj, p, s)
            if agents_since and (claude_mode == "claude-md-and-agents-md" or not claude_md):
                for pj, p, s in agents_md:
                    add(source, pj, p, s, since=agents_since)
        elif source == "codex":
            root = next((dd for dd in chain if os.path.exists(os.path.join(dd, ".git"))), d)
            left = codex_cap
            for dd in reversed(chain[:chain.index(root) + 1]):   # root down to cwd
                if left <= 0:
                    break
                for n in ("AGENTS.override.md", "AGENTS.md"):
                    p = os.path.join(dd, n)
                    s = _size(p)
                    if s:
                        add(source, project, p, s, sent=min(s, left))
                        left -= s
                        break
    _ctxfile_cache.update(at=time.time(), key=key, data=out)
    return out


_installed_cache = {"at": 0.0, "key": None, "data": None}


def _frontmatter_desc_len(path):
    """Length of a skill/agent file's `description:` — what Claude Code lists in
    every session. Only the length leaves this function."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.read(8192)
    except OSError as e:
        sys.stderr.write(f"[installed] {path}: {e}\n")
        return 0, None
    m = re.match(r"---\s*\n(.*?)\n---", head, re.S)
    if not m:
        return 0, None
    fm = m.group(1)
    name = re.search(r"^name:\s*(.+)$", fm, re.M)
    desc = re.search(r"^description:\s*(.*(?:\n[ \t]+.*)*)", fm, re.M)
    return (len(desc.group(1).strip()) if desc else 0,
            name.group(1).strip().strip("'\"") if name else None)


def _installed(cwds):
    """Claude Code skills and subagents installed for the user (~/.claude) or a
    project (<cwd>/.claude), with how big a description each adds to every session."""
    key = tuple(sorted(c for s_, c in cwds if s_ == "claude"))
    if (time.time() - _installed_cache["at"] < 60 and _installed_cache["key"] == key
            and _installed_cache["data"] is not None):
        return _installed_cache["data"]
    out = []
    roots = [("user", "*", os.path.join(P.HOME, ".claude"))]
    roots += [("project", P._leaf(c) or c, os.path.join(c, ".claude")) for c in key[:300]
              if os.path.normpath(c) != os.path.normpath(P.HOME)]
    seen = set()
    for scope, project, root in roots:
        for kind, pattern in (("skill", os.path.join(root, "skills", "*", "SKILL.md")),
                              ("agent", os.path.join(root, "agents", "*.md"))):
            for path in glob.glob(pattern):
                if path in seen or not os.path.isfile(path):   # a dangling symlink
                    continue
                seen.add(path)
                n, fm_name = _frontmatter_desc_len(path)
                name = fm_name or (os.path.basename(os.path.dirname(path)) if kind == "skill"
                                   else os.path.splitext(os.path.basename(path))[0])
                out.append({"kind": kind, "name": name, "scope": scope, "project": project,
                            "desc_chars": n})
    _installed_cache.update(at=time.time(), key=key, data=out)
    return out


def _mcp_servers():
    """Which MCP servers the user has CONFIGURED for Claude Code.

    Every connected server's tool definitions are injected into the system prompt
    of every request, so one that is never called is a standing tax on each turn.
    Read from ~/.claude.json: `mcpServers` globally plus per-project overrides.
    """
    if time.time() - _mcp_cache["at"] < 60 and _mcp_cache["data"] is not None:
        return _mcp_cache["data"]
    out = {}
    path = os.path.join(P.HOME, ".claude.json")
    try:
        with open(path) as f:
            cfg = json.load(f)
    except Exception:
        cfg = {}
    for name in (cfg.get("mcpServers") or {}):
        out.setdefault(name, {"name": name, "scope": "global", "projects": []})
    for proj, v in (cfg.get("projects") or {}).items():
        for name in ((v or {}).get("mcpServers") or {}):
            e = out.setdefault(name, {"name": name, "scope": "project", "projects": []})
            e["projects"].append(P._leaf(proj) or proj)
    for name in _codex_config()["servers"]:
        out.setdefault("codex:" + name,
                       {"name": name, "scope": "global", "projects": [], "tool": "codex"})
    for e in out.values():
        e.setdefault("tool", "claude")
    data = sorted(out.values(), key=lambda x: (x["tool"], x["name"].lower()))
    _mcp_cache.update(at=time.time(), data=data)
    return data


_CODEX_MCP_RE = __import__("re").compile(r"^\s*\[mcp_servers\.([^.\]]+)\]", __import__("re").M)


def _codex_config():
    """Codex's config.toml, read WITHOUT a TOML parser — tomllib is 3.11+ and this
    project supports 3.8. Only two things are needed and both are line-shaped."""
    path = os.path.join(P.HOME, ".codex", "config.toml")
    try:
        with open(path) as f:
            txt = f.read()
    except Exception:
        return {"servers": [], "effort": None}
    servers = sorted(set(_CODEX_MCP_RE.findall(txt)))
    m = __import__("re").search(r'^\s*model_reasoning_effort\s*=\s*"([^"]+)"', txt, __import__("re").M)
    return {"servers": servers, "effort": m.group(1) if m else None}


def build_settings():
    cur = _read_claude_settings()
    _, project_error = _project_preferences()
    return {
        "project_names_error": project_error,
        "claude_settings_path": CLAUDE_SETTINGS_PATH,
        "claude_settings_exists": os.path.exists(CLAUDE_SETTINGS_PATH),
        "claude_cleanup_days": cur.get("cleanupPeriodDays"),
        "claude_cleanup_default": CLAUDE_CLEANUP_DEFAULT,
        "cache_path": CACHE_PATH,
        "cache_bytes": os.path.getsize(CACHE_PATH) if os.path.exists(CACHE_PATH) else 0,
        "cache_files": len(_state["files"]),
    }


def save_claude_cleanup_days(value):
    """value: an int (new retention window), or None to remove the override and
    fall back to Claude Code's own default."""
    if value is not None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("cleanupPeriodDays must be a whole number of days")
        if value < 1 or value > 36500:
            raise ValueError("cleanupPeriodDays must be between 1 and 36500")
    data = _read_claude_settings()
    if value is None:
        data.pop("cleanupPeriodDays", None)
    else:
        data["cleanupPeriodDays"] = value
    _write_claude_settings(data)
    return build_settings()


def cache_action(action):
    # Clearing the store during a refresh otherwise strands its updates in the
    # old dictionary and can race a cache save. Serialize both actions too.
    with _refresh_lock:
        return _cache_action_locked(action)


def _cache_action_locked(action):
    """Rebuild or delete this app's OWN analytics cache (never a tool's logs).

    Both discard the durable ledger: sessions whose logs a tool has already pruned
    from disk exist ONLY in this cache, and nothing can bring them back. The UI
    says so before either button is pressed.
    """
    if action not in ("rebuild", "delete"):
        raise ValueError("action must be 'rebuild' or 'delete'")
    _preserve_ledger_locked()
    removed = False
    if os.path.exists(CACHE_PATH):
        try:
            os.remove(CACHE_PATH)
            removed = True
        except OSError as e:
            raise ValueError(f"could not delete the cache: {e}")
    _cache_error["v"] = None       # explicitly confirmed destructive action
    with _lock:
        had = len(_state["files"])
        _state["files"] = {}
    _gen["v"] += 1
    if action == "rebuild":
        _dirty["v"] = True
        _refresh_locked(verbose=False)
        with _lock:
            now = len(_state["files"])
        return {"action": "rebuild", "dropped": had, "files": now,
                "seconds": round(_meta["last_duration"], 1)}
    # delete: leave the store empty; the next background refresh repopulates it
    # from whatever logs are still on disk.
    _dirty["v"] = False
    return {"action": "delete", "dropped": had, "file_removed": removed}


def _cleanup_targets():
    """Directories the cleanup commands sweep, as (dir, path-glob, name-glob).

    Derived from the same globs `parser.discover()` scans, so the commands and the
    "reclaimable" figure are two views of ONE rule and cannot drift apart.
    Cursor and Hermes are absent on purpose: each keeps a single live SQLite store,
    and deleting it would destroy its chat history rather than reclaim stale logs.
    """
    t = []
    for g in P.CLAUDE_GLOBS + P.CODEX_GLOBS:
        name = os.path.basename(g)
        if P.is_zstd_path(name) and not P.zstd_available():
            # Compressed Codex rollouts are offered for deletion only where this
            # install can read them. Without a decoder their usage never reached the
            # ledger, and "the dashboard keeps what it has parsed" would be untrue.
            continue
        head = g.split("**")[0].rstrip(os.sep)
        if os.path.isdir(head):
            t.append((head, None, name))
    for g in P.CLAUDE_DESKTOP_GLOBS:                 # skip the audit.jsonl mirror
        head = g.split("**")[0].rstrip(os.sep)
        if os.path.isdir(head):
            t.append((head, "*/.claude/projects/*", "*.jsonl"))
    for r in P.COPILOT_ROOTS:                        # sessions are .json AND .jsonl
        ws = os.path.join(r, "User", "workspaceStorage")
        if os.path.isdir(ws):
            t.append((ws, "*/chatSessions/*", None))
        ew = os.path.join(r, "User", "globalStorage", "emptyWindowChatSessions")
        if os.path.isdir(ew):
            t.append((ew, None, None))
    return t


def _swept_by_cleanup(path, targets):
    """True if the generated commands would delete this file."""
    import fnmatch
    norm = path.replace("\\", "/")
    for d, pathglob, nameglob in targets:
        if not norm.startswith(d.replace("\\", "/").rstrip("/") + "/"):
            continue
        if pathglob and not fnmatch.fnmatch(norm, "*" + pathglob.lstrip("*")):
            continue
        if nameglob and not fnmatch.fnmatch(os.path.basename(norm), nameglob):
            continue
        return True
    return False


def _is_stale(mtime, now, days):
    """Exactly the predicate this platform's cleanup command uses, so the
    "reclaimable" figure always equals what running it would delete.

    POSIX `find -mtime +N` compares the age in WHOLE 24h units and matches only
    when that integer is > N (so a 90.5-day-old file is NOT matched by +90).
    PowerShell's `LastWriteTime -lt (Get-Date).AddDays(-N)` is an exact instant.
    """
    if not mtime:
        return False
    if IS_WINDOWS:
        return mtime < now - days * 86400
    return int((now - mtime) // 86400) > days


def _cleanup_plan(days=90):
    """Delete-old-logs commands for THIS machine: real paths, right shell.

    The dashboard never deletes anything itself — it hands over commands the user
    can read first. Paths come from the parser's own globs, so they are correct on
    macOS, Linux and Windows alike."""
    cmds = []
    for d, pathglob, nameglob in _cleanup_targets():
        if IS_WINDOWS:
            filt = f'-Filter {nameglob} ' if nameglob else ""
            frag = pathglob.strip("*/").split("/")[0] if pathglob else None
            extra = f'$_.FullName -like "*{frag}*" -and ' if frag else ""
            cmds.append(f'Get-ChildItem -LiteralPath "{d}" -Recurse -File {filt}| '
                        f'Where-Object {{ {extra}'
                        f'$_.LastWriteTime -lt (Get-Date).AddDays(-{days}) }} | Remove-Item -Force')
        else:
            pf = f"-path '{pathglob}' " if pathglob else ""
            nf = f"-name '{nameglob}' " if nameglob else ""
            cmds.append(f"find '{d}' {pf}{nf}-type f -mtime +{days} -delete")
    return {"shell": "PowerShell" if IS_WINDOWS else "bash / zsh",
            "days": days, "commands": cmds}


def build_storage():
    # Only scalar aggregate fields are used below; copy them under the refresh
    # lock, then release it before the filesystem scans.
    with _refresh_lock, _lock:
        items = list(_state["files"].items())
        preferences, _ = _project_preferences()
        files = [a for _, a in N.project_items(items, _local_id(), preferences)]
    per, rows, growth = {}, [], {}
    for agg in files:
        src = agg.get("source", "?")
        slot = per.setdefault(src, {"source": src, "files": 0, "bytes": 0,
                                    "archived_files": 0})
        if agg.get("archived"):
            slot["archived_files"] += 1
            continue                       # pruned from disk: costs no space now
        size = int(agg.get("size") or 0)
        slot["files"] += 1
        slot["bytes"] += size
        last = agg.get("last_ts") or ""
        day = last[:10] or "unknown"
        gk = (day, src)
        growth[gk] = growth.get(gk, 0) + size
        if size:
            rows.append({
                "path": agg.get("path", ""),
                "source": src,
                "project": agg.get("project") or "(unknown)",
                "title": agg.get("title"),
                "bytes": size,
                "mtime": agg.get("mtime") or 0,
                "last": last,
            })
    rows.sort(key=lambda r: -r["bytes"])
    # Reclaimable is computed over EVERY live file, not over the truncated list
    # the UI receives, so the headline number can't quietly undercount.
    now = time.time()
    reclaim = {}
    targets = _cleanup_targets()
    cleanable = [r for r in rows if _swept_by_cleanup(r["path"], targets)]
    for d in (30, 90, 180):
        stale = [r for r in cleanable if _is_stale(r["mtime"], now, d)]
        reclaim[str(d)] = {"files": len(stale), "bytes": sum(r["bytes"] for r in stale)}
    try:
        du = shutil.disk_usage(HOME)
        disk = {"total": du.total, "used": du.used, "free": du.free}
    except Exception:
        disk = {"total": 0, "used": 0, "free": 0}
    try:
        cache_bytes = os.path.getsize(CACHE_PATH)
    except OSError:
        cache_bytes = 0
    return {
        "generated_at": time.time(),
        "sources": sorted(per.values(), key=lambda r: -r["bytes"]),
        "files": rows[:1000],
        "files_total": len(rows),
        "reclaimable": reclaim,
        "cleanup": _cleanup_plan(),
        "platform": ("windows" if IS_WINDOWS else
                     "macos" if sys.platform == "darwin" else "linux"),
        "growth": [{"date": d, "source": s, "bytes": b} for (d, s), b in growth.items()],
        "extras": _extras(),
        "disk": disk,
        "cache_bytes": cache_bytes,
        "home": HOME,
    }


# ---------------------------------------------------------------------------
# Devices — see your other machines' usage here, and let them see this one's.
# Strictly opt-in from Settings over the local network. Device sharing is one
# separate path for data to leave this machine; other paths are confirmed
# one-time account lookups and user-clicked software updates. Two separate switches:
#   * Share: a SECOND, read-only listener on the network (PEER_PORT) answering one
#     route, GET /api/peer/export, and only to a caller holding this device's
#     pairing code. The dashboard itself stays on 127.0.0.1, so its write
#     endpoints are never reachable from the network.
#   * Connect: pull another device's export every PEER_PULL_EVERY seconds and keep
#     the last copy in .peers/<id>.json, so it still shows while that one sleeps.
# An export carries only this machine's OWN logs, never the copies it pulled, so
# two devices connected both ways never count each other twice. Nothing is
# encrypted: the code keeps others on the Wi-Fi from reading it, not from sniffing.
# ---------------------------------------------------------------------------
PEERS_PATH = os.path.join(DATA_DIR, ".peers.json")   # this install's id, sharing code, connections
PEER_DIR = os.path.join(DATA_DIR, ".peers")          # the last copy pulled from each device
PEER_PORT = 7879
PEER_PULL_EVERY = 60
PEER_PROTO = 1
PEER_MAX_BYTES = 512 * 1024 * 1024               # decompressed; a typical export is a few MB
_CODE_ALPHA = "ABCDEFGHJKMNPQRSTVWXYZ23456789"   # no 0/O, 1/I/L or U: it is typed by hand
_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_START = int(time.time())

_peer_lock = threading.RLock()
_sync_lock = threading.Lock()     # one pull / connect / disconnect at a time
_peer = {"cfg": None, "mirrors": {}, "server": None, "share_error": None,
         "pulled_by": {}, "export": None}


def _new_code():
    raw = "".join(secrets.choice(_CODE_ALPHA) for _ in range(12))
    return "-".join(raw[i:i + 4] for i in range(0, 12, 4))


def _norm_code(c):
    return re.sub(r"[^A-Z0-9]", "", str(c or "").upper())


def _save_peer_cfg():
    """Atomic, and 0600: it holds pairing codes."""
    tmp = PEERS_PATH + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(_peer["cfg"], f, indent=1)
    os.replace(tmp, PEERS_PATH)


def _peer_cfg():
    with _peer_lock:
        if _peer["cfg"] is None:
            cfg, fresh = {}, not os.path.exists(PEERS_PATH)
            if not fresh:
                try:
                    with open(PEERS_PATH, encoding="utf-8") as f:
                        cfg = json.load(f)
                except (OSError, ValueError) as e:
                    sys.stderr.write(f"[devices] {PEERS_PATH} unreadable, starting empty: {e}\n")
            if not isinstance(cfg, dict):
                cfg = {}
            if not _ID_RE.match(str(cfg.get("device_id") or "")):
                cfg["device_id"], fresh = uuid.uuid4().hex, True
            share = cfg.setdefault("share", {})
            share.setdefault("on", False)
            share.setdefault("code", None)
            share.setdefault("port", PEER_PORT)
            cfg.setdefault("peers", {})
            _peer["cfg"] = cfg
            if fresh:
                _save_peer_cfg()
        return _peer["cfg"]


def _local_id():
    return _peer_cfg()["device_id"]


def _local_id_readonly():
    """Read an existing local device id without creating peer preferences."""
    with _peer_lock:
        cfg = _peer.get("cfg")
        if isinstance(cfg, dict) and _ID_RE.fullmatch(str(cfg.get("device_id") or "")):
            return cfg["device_id"]
        try:
            with open(PEERS_PATH, "rb") as stream:
                raw = stream.read(65537)
            if len(raw) > 65536:
                return None
            value = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None
        device = value.get("device_id") if isinstance(value, dict) else None
        return device if isinstance(device, str) and _ID_RE.fullmatch(device) else None


def _mirror_path(pid):
    return os.path.join(PEER_DIR, pid + ".json")


def _set_mirror(pid, m):
    """Accept current or explicitly compatible copies; reject unknown shapes."""
    with _peer_lock:
        p = _peer_cfg()["peers"].get(pid)
        if p is None:                          # disconnected while the pull ran
            return
        if not _peer_cache_ok(m.get("cache_version")):
            _peer["mirrors"].pop(pid, None)
            p["error"] = ("Its saved copy is from a different AgentTelemetry version. "
                          "Update both devices to the same version.")
            return
        files = m.get("files") or {}
        for a in files.values():
            a["_device"] = pid
            a.pop("model_calls", None)         # never exported: an honest copy has taken them off
        _peer["mirrors"][pid] = files


def _load_mirrors():
    for pid in list(_peer_cfg()["peers"]):
        try:
            with open(_mirror_path(pid), encoding="utf-8") as f:
                m = json.load(f)
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as e:
            sys.stderr.write(f"[devices] copy of {pid} unreadable: {e}\n")
            continue
        _set_mirror(pid, m)


def _peer_items():
    with _peer_lock:
        restored = {pid for pid, p in _peer_cfg()["peers"].items() if p.get("restored")}
        items = [(pid, path, a) for pid, files in _peer["mirrors"].items()
                 for path, a in files.items()]
    if restored & {pid for pid, _, _ in items}:
        # A restored computer's logs may have come along to this one (a migrated home
        # folder): this machine's copy counts, never both. A paired device's logs are
        # its own, so only restored copies are compared.
        with _lock:
            here = {_portable_id(path, a) for path, a in _state["files"].items()}
        here.discard(None)
        items = [(pid, path, a) for pid, path, a in items
                 if pid not in restored or _portable_id(path, a) not in here]
    return [(f"peer:{pid}:{path}", a) for pid, path, a in items]


def _portable_id(path, agg):
    """A conversation's id that is the same on every computer holding its log: the
    tool and the UUID in the log's file name (as replay.conversation_ids)."""
    leaf = P._leaf(agg.get("path") if isinstance(agg.get("path"), str) else path)
    match = _UUID.search(leaf.lower()) if isinstance(agg.get("source"), str) else None
    return (agg["source"], match.group(0)) if match else None


def _devices_meta():
    cfg = _peer_cfg()
    out = [{"id": cfg["device_id"], "name": DEVICE["name"], "os": DEVICE["os"], "local": True}]
    with _peer_lock:
        for pid, p in cfg["peers"].items():
            out.append({"id": pid, "name": p.get("name") or "Other device", "os": p.get("os") or "",
                        "local": False, "synced": p.get("last_ok"), "error": p.get("error"),
                        "restored": p.get("restored"), "shown": pid in _peer["mirrors"]})
    return out


# What leaves this machine for each log: what build_payload reads, nothing else.
# Parser resume state, the working directory and MCP/skill setup stay here.
_EXPORT_KEYS = ("source", "path", "mtime", "archived", "project", "title", "branch", "editor",
                "entry", "cliver", "subagent", "first_ts", "last_ts", "records", "tools",
                "skills", "ctx", "hourly", "reads", "totals", "sessions", "open_ctx",
                "opencode_ids", "opencode_messages", "compactions", "copilot_sdk", "antigravity", "cursor",
                # per-day counts only ({date: [readable, please, thanks]}), never prompt text
                "courtesy",
                # usage Claude Code billed but didn't log (_with_unlogged): totals only
                "unlogged")
_ANTIGRAVITY_SESSION_EXPORT_KEYS = frozenset((
    "_sid", "id", "conversation_id", "title", "project", "branch", "model", "start", "end",
    "subagent", "subagent_type", "subagent_role", "parent_id", "root_id", "nesting_depth",
    "records", "days", "compactions", "activity_dates", "usage_status", "usage_availability",
    "model_status", "detail_status", "record_availability", "user_messages",
    "assistant_messages", "tool_calls", "subagent_requests", "in", "out", "cr", "cc",
    "reason", "response_out", "req", "asst", "user", "tools", "active", "effort", "reasoning_effort",
    "efforts",
))
_CURSOR_SESSION_EXPORT_FIELDS = frozenset((
    "_sid", "id", "title", "project", "branch", "model", "models", "nmodels",
    "current_model", "current_context_tokens", "current_context_limit", "current_context_percent", "current_context_asof",
    "requested_models", "requested_model_status", "response_model_status",
    "start", "end", "subagent", "subagent_type", "parent_id",
    "records", "days", "usage_status", "usage_availability", "model_status",
    "detail_status", "record_availability", "undated_usage", "in", "out", "cr", "cc", "cc5", "cc1",
    "reason", "req", "asst", "user", "tools", "active", "prem", "cost", "mode",
    "lines_add", "lines_del", "think_ms", "subagents", "archived_session",
))
_CURSOR_EXPORT_NUMERIC_FIELDS = frozenset((
    "in", "out", "cr", "cc", "cc5", "cc1", "reason", "response_out", "req", "asst",
    "user", "tools", "active", "prem", "cost", "ws", "lines_add", "lines_del",
    "think_ms", "subagents",
))
_CURSOR_EXPORT_SUMMARY_FIELDS = frozenset((
    "usage_status", "usage_availability", "model_status", "detail_status", "record_availability",
))


def _cursor_export_text(value, limit=160):
    if not isinstance(value, str):
        return None
    value = " ".join("".join(ch for ch in value if not unicodedata.category(ch).startswith("C")).split())
    value = value.strip()[:limit]
    if (not value or value.startswith(("/", "\\", "~/", "~\\"))
            or re.search(r"(?:^|\s)[A-Za-z]:[\\/].+", value)
            or re.search(r"(?:^|\s)/(?:Users|home|private|tmp|var|opt)/", value)):
        return None
    return value


def _cursor_export_id(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value):
        return None
    return value.lower()


def _cursor_export_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) and 0 <= value <= 10**15 else None
    except (OverflowError, TypeError, ValueError):
        return None


def _cursor_export_undated_usage(value):
    """Keep only bounded integer counters for Cursor usage without a safe date."""
    if not isinstance(value, dict):
        return {}
    safe = {}
    for field in ("in", "out", "asst"):
        number = value.get(field)
        if type(number) is int and 0 <= number <= 10**15:
            safe[field] = number
    return safe


def _cursor_export_records(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for key, row in list(value.items())[:20_000]:
        if not isinstance(key, str) or "\t" not in key or not isinstance(row, dict):
            continue
        day, model = key.split("\t", 1)
        if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or P._from_iso(day) is None
                or not model or len(model) > 160 or _cursor_export_text(model, 160) != model):
            continue
        safe = {}
        for field in _CURSOR_EXPORT_NUMERIC_FIELDS:
            if field not in row:
                continue
            number = _cursor_export_number(row.get(field))
            if number is not None:
                safe[field] = number
        status = row.get("usage_status")
        if isinstance(status, str) and status in _AG_USAGE_STATES:
            safe["usage_status"] = status
        availability = _ag_availability(row.get("usage_availability"))
        if availability:
            safe["usage_availability"] = availability
        if safe:
            result[key] = safe
    return result


def _cursor_export_days(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for day, row in list(value.items())[:20_000]:
        if (not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)
                or P._from_iso(day) is None or not isinstance(row, dict)):
            continue
        safe = {field: number for field in _CURSOR_EXPORT_NUMERIC_FIELDS
                if (number := _cursor_export_number(row.get(field))) is not None}
        if safe:
            result[day] = safe
    return result


def _cursor_export_session(session):
    if not isinstance(session, dict):
        return None
    out = {field: session[field] for field in _CURSOR_SESSION_EXPORT_FIELDS if field in session}
    native_id = _cursor_export_id(session.get("_sid"))
    if native_id:
        out["_sid"] = native_id
        out["id"] = native_id[:8]
    else:
        out.pop("_sid", None)
        display_id = session.get("id")
        if isinstance(display_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,8}", display_id):
            out["id"] = display_id
        else:
            out.pop("id", None)
    for field in ("parent_id",):
        identity = _cursor_export_id(session.get(field))
        if identity:
            out[field] = identity
        else:
            out.pop(field, None)
    for field in ("title", "project", "branch", "model", "current_model", "mode", "subagent_type"):
        safe_text = _cursor_export_text(out.get(field), 160)
        if safe_text:
            out[field] = safe_text
        else:
            out.pop(field, None)
    for field in ("start", "end"):
        value = out.get(field)
        if not isinstance(value, str) or len(value) > 80 or P._from_iso(value) is None:
            out.pop(field, None)
    models = out.get("models")
    if isinstance(models, list):
        out["models"] = [safe for value in models[:6]
                         if (safe := _cursor_export_text(value, 160))]
    else:
        out.pop("models", None)
    for field in ("nmodels",):
        value = out.get(field)
        if type(value) is not int or not 0 <= value <= 10**6:
            out.pop(field, None)
    requested = out.get("requested_models")
    if isinstance(requested, list):
        out["requested_models"] = list(dict.fromkeys(
            safe for value in requested[:6] if (safe := _cursor_export_text(value, 160))))
    else:
        out.pop("requested_models", None)
    for field in ("current_context_tokens", "current_context_limit"):
        if field in out:
            number = _cursor_export_number(out.get(field))
            if number is None:
                out.pop(field, None)
            else:
                out[field] = int(number)
    if "current_context_percent" in out:
        value = out.get("current_context_percent")
        number = _cursor_export_number(value)
        if number is None or number > 100:
            out.pop("current_context_percent", None)
        else:
            out["current_context_percent"] = number
    if "current_context_asof" in out:
        value = out.get("current_context_asof")
        if not isinstance(value, str) or len(value) > 80 or P._from_iso(value) is None:
            out.pop("current_context_asof", None)
    if "undated_usage" in out:
        safe_undated_usage = _cursor_export_undated_usage(out.get("undated_usage"))
        if safe_undated_usage:
            out["undated_usage"] = safe_undated_usage
        else:
            out.pop("undated_usage", None)
    for field in ("subagent", "archived_session"):
        if field in out and not isinstance(out[field], bool):
            out.pop(field, None)
    for field in _CURSOR_EXPORT_NUMERIC_FIELDS:
        if field not in out:
            continue
        number = _cursor_export_number(out.get(field))
        if number is None:
            out.pop(field, None)
        else:
            out[field] = number
    if "records" in out:
        out["records"] = _cursor_export_records(out["records"])
    if "days" in out:
        out["days"] = _cursor_export_days(out["days"])
    status = out.get("usage_status")
    if not isinstance(status, str) or status not in _AG_USAGE_STATES:
        out.pop("usage_status", None)
    availability = _ag_availability(out.get("usage_availability"))
    if availability:
        out["usage_availability"] = availability
    else:
        out.pop("usage_availability", None)
    for field in ("model_status", "detail_status"):
        if not isinstance(out.get(field), str) or out[field] not in _AG_USAGE_STATES:
            out.pop(field, None)
    for field in ("requested_model_status", "response_model_status"):
        if not isinstance(out.get(field), str) or out[field] not in _AG_USAGE_STATES:
            out.pop(field, None)
    record_availability = _ag_record_availability(out.get("record_availability"))
    if record_availability:
        out["record_availability"] = record_availability
    else:
        out.pop("record_availability", None)
    out["source"] = "cursor"
    return out


def _cursor_export_summary(value):
    if not isinstance(value, dict):
        return {}
    out = {field: value[field] for field in _CURSOR_EXPORT_SUMMARY_FIELDS if field in value}
    for field in ("usage_status", "model_status", "detail_status"):
        if not isinstance(out.get(field), str) or out[field] not in _AG_USAGE_STATES:
            out.pop(field, None)
    availability = _ag_availability(out.get("usage_availability"))
    if availability:
        out["usage_availability"] = availability
    else:
        out.pop("usage_availability", None)
    record_availability = _ag_record_availability(out.get("record_availability"))
    if record_availability:
        out["record_availability"] = record_availability
    else:
        out.pop("record_availability", None)
    return out


def _cursor_export_agg(agg):
    out = {"source": "cursor"}
    for field in ("project", "title", "branch", "editor", "ide", "first_ts", "last_ts"):
        value = _cursor_export_text(agg.get(field), 160)
        if value:
            out[field] = value
    if isinstance(agg.get("archived"), bool):
        out["archived"] = agg["archived"]
    out["records"] = _cursor_export_records(agg.get("records"))
    sessions = agg.get("sessions") if isinstance(agg.get("sessions"), list) else []
    out["sessions"] = [safe for session in sessions
                        if (safe := _cursor_export_session(session)) is not None]
    summary = _cursor_export_summary(agg.get("cursor"))
    if summary:
        out["cursor"] = summary
    raw_tools = agg.get("tools") if isinstance(agg.get("tools"), dict) else {}
    tools = {}
    for key, count in list(raw_tools.items())[:20_000]:
        if not isinstance(key, str) or "\t" not in key:
            continue
        day, name = key.split("\t", 1)
        safe_name = _cursor_export_text(name, 100)
        number = _cursor_export_number(count)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and P._from_iso(day) and safe_name and number is not None:
            tools[day + "\t" + safe_name] = number
    out["tools"] = tools
    raw_hourly = agg.get("hourly") if isinstance(agg.get("hourly"), dict) else {}
    hourly = {}
    for key, row in list(raw_hourly.items())[:20_000]:
        if not isinstance(key, str) or "\t" not in key or not isinstance(row, dict):
            continue
        day, hour = key.split("\t", 1)
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or P._from_iso(day) is None or not hour.isdigit() or int(hour) > 23:
            continue
        safe = {field: number for field in ("tokens", "msgs")
                if (number := _cursor_export_number(row.get(field))) is not None}
        if safe:
            hourly[day + "\t" + hour] = safe
    out["hourly"] = hourly
    return out


def _cursor_export_ai_lines(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    fields = ("tab_suggested", "tab_accepted", "composer_suggested", "composer_accepted")
    for day, row in list(value.items())[:20_000]:
        if (not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)
                or P._from_iso(day) is None or not isinstance(row, dict)):
            continue
        safe = {field: number for field in fields
                if (number := _cursor_export_number(row.get(field))) is not None}
        if safe:
            result[day] = safe
    return result


def _cursor_store_export_key(path):
    if not isinstance(path, (str, os.PathLike)):
        return None
    try:
        normalized = os.path.normcase(os.path.normpath(os.fspath(path)))
    except (OSError, TypeError, ValueError):
        return None
    if not normalized:
        return None
    digest = hashlib.sha256(("agent-telemetry-peer-cursor-store-v1\0" + normalized).encode(
        "utf-8", errors="surrogatepass")).hexdigest()
    return "cursor:store:" + digest


def _export_repos(agg, out, repo_of):
    """Name the public, licensed repository a log's folder is a checkout of, for Replay's
    open-source chapter on the receiving device (the log's folder is not exported for it).
    A file that holds several sessions (a store: OpenCode, Hermes, OpenClaw, Cursor) names
    it per session, as the receiver reads it (RP._buckets); the ledger's own dicts are
    never changed."""
    sessions = out.get("sessions")
    if (isinstance(sessions, list) and sessions
            and all(isinstance(s, dict) and "records" in s for s in sessions)):
        named = [(s, repo_of(s.get("cwd") or agg.get("cwd"), s.get("project") or agg.get("project")))
                 for s in sessions]
        if any(r for _, r in named):
            out["sessions"] = [dict(s, replay_repo=r) if r else s for s, r in named]
        return
    repo = repo_of(agg.get("cwd"), agg.get("project"))
    if repo:
        out["replay_repo"] = repo


def _export_agg(agg, repo_of=None):
    a = (_cursor_export_agg(agg) if agg.get("source") == "cursor"
         else {k: agg[k] for k in _EXPORT_KEYS if k in agg})
    if repo_of is not None:
        _export_repos(agg, a, repo_of)
    if agg.get("source") == "antigravity":
        # Keep only the safe summary contract. In particular, the private
        # workspace cwd used by the local editor projection never leaves here.
        if isinstance(a.get("sessions"), list):
            a["sessions"] = [safe for session in a["sessions"]
                              if (safe := _ag_export_session(session)) is not None]
        if "antigravity" in a:
            a["antigravity"] = _ag_export_summary(a["antigravity"])
        # Preserve only a canonical, fully validated native UUID so peers can
        # deduplicate this conversation after its private database path is removed.
        identity = SN.identity(agg, {})
        if not identity:
            for session in agg.get("sessions", []):
                if isinstance(session, dict):
                    identity = SN.identity(agg, session)
                    if identity:
                        break
        if identity:
            a["conversation_id"] = identity
        else:
            a.pop("conversation_id", None)
        # The receiver can identify and deduplicate a conversation by UUID; the
        # local database path contains a private home directory and is unnecessary.
        a.pop("path", None)
    if "unlogged" in a and (agg.get("_retained") or agg.get("model_calls")):
        # These stay here, so what they take off the estimate is taken off now
        runs = [{**run, **{k: run[k].isoformat() for k in ("after", "end", "before") if run[k]}}
                for run in _unlogged_runs(agg)]
        a["unlogged"] = {**a["unlogged"], "runs": runs}
    # resolved here: Codex's editor lookup reads THIS machine's editor storage
    a["ide"] = P._ide_of(agg["source"], agg)
    # the still-open last turn folded in, so the importer needs no parser state
    a["activity"] = P.activity_of(agg)
    st = agg.get("state") or {}
    if agg.get("source") == "cursor":
        ai_lines = _cursor_export_ai_lines(st.get("ai_lines"))
        a["state"] = {"ai_lines": ai_lines} if ai_lines else {}
    else:
        a["state"] = {k: st[k] for k in ("dom_model", "ai_lines") if k in st}
    return a


def _export_body():
    """gzip'd JSON of this machine's own aggregates, rebuilt only when they changed (or
    the repositories it may name for Replay did: GitHub's answers are kept apart)."""
    public = _replay_shared_public()
    named = hashlib.sha256("\n".join(sorted(public)).encode("utf-8")).hexdigest()[:8]
    etag = f'"{_local_id()[:12]}-{_START}-{_gen["v"]}-{CACHE_VERSION}-{named}"'
    cached = _peer["export"]
    if cached and cached[0] == etag:
        return cached
    # the parser mutates aggregates in place while it runs
    if not _refresh_lock.acquire(timeout=20):
        raise TimeoutError
    try:
        with _lock:
            items = list(_state["files"].items())
        # The receiving device cannot resolve our local directory symlinks.
        # Deduplicate those aliases here while retaining all raw ledger entries.
        claude = _one_per_conversation([(p, a) for p, a in items if a.get("source") == "claude"])
        antigravity = _one_per_conversation([(p, a) for p, a in items if a.get("source") == "antigravity"])
        claude_selected = {id(a) for a in claude}
        antigravity_selected = {id(a) for a in antigravity}
        files = {}
        unknown_antigravity = 0
        # Replay's open-source chapter on the other device: which of these folders are
        # public, licensed repositories (only the repository is added, never a folder).
        repo_of = _peer_repo_lookup(public, items)
        for path, aggregate in items:
            source = aggregate.get("source")
            if source == "claude" and id(aggregate) not in claude_selected:
                continue
            if source == "antigravity":
                if id(aggregate) not in antigravity_selected:
                    continue
                identity = aggregate.get("conversation_id")
                if not isinstance(identity, str) or not _UUID.fullmatch(identity):
                    identity = next((SN.identity(aggregate, session) for session in aggregate.get("sessions", [])
                                     if isinstance(session, dict) and SN.identity(aggregate, session)), None)
                if isinstance(identity, str) and _UUID.fullmatch(identity):
                    export_key = "antigravity:" + identity.lower()
                else:
                    unknown_antigravity += 1
                    export_key = "antigravity:unidentified:" + str(unknown_antigravity)
            elif source == "cursor":
                export_key = _cursor_store_export_key(aggregate.get("path", path))
                if not export_key:
                    continue
            else:
                export_key = path
            files[export_key] = _export_agg(aggregate, repo_of)
    finally:
        _refresh_lock.release()
    doc = {"proto": PEER_PROTO, "cache_version": CACHE_VERSION, "device_id": _local_id(),
           "device": DEVICE, "app": VERSION.get("describe") or VERSION.get("commit"),
           "files": files}
    _peer["export"] = (etag, gzip.compress(json.dumps(doc).encode("utf-8"), 6))
    return _peer["export"]


class PeerHandler(BaseHTTPRequestHandler):
    """The only thing on this machine reachable from the network, and only while
    sharing is on: one read-only route behind the pairing code."""
    server_version = "AgentTelemetry"

    def log_message(self, *a):
        pass

    def _plain(self, code, text):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] != "/api/peer/export":
            self._plain(404, "not found")
            return
        share = _peer_cfg()["share"]
        auth = self.headers.get("Authorization") or ""
        given = _norm_code(auth[7:] if auth[:7].lower() == "bearer " else "")
        want = _norm_code(share.get("code"))
        if not (share.get("on") and want and hmac.compare_digest(given.encode(), want.encode())):
            time.sleep(1)                      # every wrong guess costs a second
            self._plain(401, "pairing code required")
            return
        with _peer_lock:
            _peer["pulled_by"][self.client_address[0]] = {
                "at": time.time(),
                "name": urllib.parse.unquote(self.headers.get("X-AgentTelemetry-Device") or "")[:80]}
        try:
            etag, body = _export_body()
        except TimeoutError:
            self._plain(503, "busy parsing, try again shortly")
            return
        # where else this device answers, so the reader can fall back when the
        # address it was given stops working (a new IP, a .local lookup that failed)
        port = self.server.server_address[1]
        addrs = ", ".join(f"{a}:{port}" for a in _lan_addrs())
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("X-AgentTelemetry-Addrs", addrs)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        self.send_header("X-AgentTelemetry-Addrs", addrs)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def _share_start():
    port = int(_peer_cfg()["share"].get("port") or PEER_PORT)
    with _peer_lock:
        if _peer["server"]:
            return True
        try:
            srv = Server(("0.0.0.0", port), PeerHandler)
        except OSError as e:
            _peer["share_error"] = f"Couldn't open port {port}: {e.strerror or e}"
            sys.stderr.write(f"[devices] {_peer['share_error']}\n")
            return False
        _peer["server"], _peer["share_error"] = srv, None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sys.stderr.write(f"[devices] sharing this device's usage on port {port}\n")
    return True


def _share_stop():
    with _peer_lock:
        srv, _peer["server"] = _peer["server"], None
        _peer["pulled_by"].clear()
    if srv:
        srv.shutdown()
        srv.server_close()
        sys.stderr.write("[devices] sharing stopped\n")


_HOME_NETS = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8")]
_VIRTUAL_NETS = [ipaddress.ip_network(n) for n in ("172.16.0.0/12", "100.64.0.0/10")]
_addr_cache = {"at": 0.0, "v": []}


def _lan_addrs():
    """How the other device can reach this one: its .local name (stable across
    networks), then its Wi-Fi/Ethernet address.

    The address the OS would use to reach the internet is not enough on its own. A
    VPN takes that route over (1.1.1.1's WARP answers as 172.16.0.2), and so can a
    VM or WSL adapter, and nothing else on the Wi-Fi can reach those. So every
    address the machine holds is ranked: home and office ranges first, then the
    ranges VPNs, WSL, Docker and Tailscale use, which are shown only when there's
    nothing better."""
    if time.time() - _addr_cache["at"] < 30:
        return _addr_cache["v"]
    names, ips = [], []
    if sys.platform == "darwin":
        try:
            n = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True,
                               text=True, timeout=2).stdout.strip()
            if n:
                names.append(n + ".local")
        except (OSError, subprocess.SubprocessError) as e:
            sys.stderr.write(f"[devices] scutil failed: {e}\n")
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 9))        # a UDP connect only picks a route; nothing is sent
            ips.append(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    try:                                       # every adapter's address on Windows and macOS
        ips += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    rank = {}
    for ip in ips:
        try:
            a = ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified:
            continue
        rank.setdefault(ip, 0 if any(a in n for n in _HOME_NETS)
                        else 1 if any(a in n for n in _VIRTUAL_NETS) else 2)
    best = min(rank.values(), default=None)
    out = names + [ip for ip, r in rank.items() if r == best][:2]
    _addr_cache.update(at=time.time(), v=out)
    return out


def _hostport(addr):
    """(host, port) from what the user typed: 192.168.1.20, its-name.local:7879,
    or a pasted http:// URL."""
    a = re.sub(r"^\s*https?://", "", str(addr or "").strip()).split("/")[0]
    m = re.fullmatch(r"([A-Za-z0-9.-]+)(?::(\d{1,5}))?", a)
    port = int(m.group(2) or PEER_PORT) if m else 0
    if not m or not 0 < port < 65536:
        raise ValueError("Enter the other device's address, like 192.168.1.20 or its-name.local")
    return m.group(1).lower(), port


def _addr_key(addr):
    try:
        return "%s:%d" % _hostport(addr)
    except ValueError:
        return None


_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # it's the LAN


class _Unreachable(ValueError):
    """Nothing answered at that address, so another one may still work."""


_REACH_HINT = ("Check that both devices are on the same Wi-Fi and that the other one's "
               "firewall lets AgentTelemetry in. A VPN (like 1.1.1.1 with WARP) on either "
               "device can also get in the way.")


def _reach(addr):
    """Fail in seconds, not the pull's 30s, and say why in words: a name that
    didn't resolve, a port with nothing on it, or silence."""
    host, port = _hostport(addr)
    try:
        socket.create_connection((host, port), timeout=5).close()
    except socket.gaierror:
        raise _Unreachable(f"Couldn't find {host} on this network. Try its IP address instead; "
                           "it's shown under Share this device over there.")
    except ConnectionRefusedError:
        raise _Unreachable(f"Nothing is listening at {host}:{port}. Turn on sharing on that "
                           "device, and check the address.")
    except socket.timeout:
        raise _Unreachable(f"{host}:{port} didn't answer. {_REACH_HINT}")
    except OSError as e:
        raise _Unreachable(f"Couldn't reach {host}:{port} ({e.strerror or e}). {_REACH_HINT}")
    return host, port


def _alt_addrs(headers):
    """The other addresses the sharing device says it answers on."""
    out = []
    for a in (headers.get("X-AgentTelemetry-Addrs") or "").split(","):
        k = _addr_key(a)
        if k and k not in out:
            out.append(k)
    return out[:4]


def _pull(addr, code, etag=None, timeout=30):
    """(export, etag, other addresses) from another device. export is None when
    it hasn't changed."""
    host, port = _reach(addr)
    req = urllib.request.Request(f"http://{host}:{port}/api/peer/export", headers={
        "Authorization": "Bearer " + _norm_code(code), "Accept-Encoding": "gzip",
        # quoted: a header is Latin-1, and names are not ("Uttam’s MacBook Air")
        "X-AgentTelemetry-Device": urllib.parse.quote(DEVICE["name"])})
    if etag:
        req.add_header("If-None-Match", etag)
    try:
        with _NO_PROXY.open(req, timeout=timeout) as r:
            raw = r.read(PEER_MAX_BYTES + 1)
            new_etag = r.headers.get("ETag")
            alts = _alt_addrs(r.headers)
            gz = (r.headers.get("Content-Encoding") or "").lower() == "gzip"
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None, etag, _alt_addrs(e.headers)
        if e.code == 401:
            raise ValueError("The pairing code was rejected. Check it in the other device's "
                             "Settings → Your devices.")
        if e.code == 503:
            raise ValueError("That device is still parsing its logs; it will be retried.")
        raise ValueError(f"That address answered HTTP {e.code}, not as AgentTelemetry.")
    except (urllib.error.URLError, OSError) as e:
        raise _Unreachable(f"Couldn't reach {host}:{port} ({getattr(e, 'reason', e)}). "
                           f"{_REACH_HINT}")
    if gz:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as g:
            raw = g.read(PEER_MAX_BYTES + 1)
    if len(raw) > PEER_MAX_BYTES:
        raise ValueError("That device's export is too large.")
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    return _check_export(data, "That address answered, but not as AgentTelemetry.",
                         "That device runs a different AgentTelemetry version ({app}). "
                         "Update both to the same version."), new_etag, alts


def _check_export(data, not_ours, other_version):
    """A peer export as /api/peer/export serves it, or ValueError. Malformed entries
    are dropped: one would break the whole payload."""
    if (not isinstance(data, dict) or data.get("proto") != PEER_PROTO
            or not isinstance(data.get("files"), dict)
            or not _ID_RE.match(str(data.get("device_id") or ""))):
        raise ValueError(not_ours)
    if not _peer_cache_ok(data.get("cache_version")):
        raise ValueError(other_version.format(app=data.get("app") or "unknown"))
    data["files"] = {p: a for p, a in data["files"].items()
                     if isinstance(p, str) and isinstance(a, dict) and isinstance(a.get("source"), str)
                     and isinstance(a.get("records", {}), dict)
                     and isinstance(a.get("sessions", []), list)}
    return data


def import_restored_copy(data, restored_at=None):
    """Show another computer's history from a backup of its export (what
    /api/peer/export serves), as that computer: a device like a paired one that is
    never pulled, so it stays exactly as backed up until it is removed. Used when a
    computer is lost; Pro's cloud backup calls it. Returns the device's id.

    This machine's own copies of the same conversations win (see _peer_items), so a
    new computer that brought the old one's logs along never counts them twice."""
    data = _check_export(data, "That isn't an AgentTelemetry backup.",
                         "That backup is from AgentTelemetry {app}, which this version can't read. "
                         "Update AgentTelemetry, then restore it again.")
    pid = data["device_id"]
    cfg = _peer_cfg()
    if pid == cfg["device_id"]:
        raise ValueError("That backup is from this computer, so its history is already here. "
                         "Use a local backup to go back to an earlier copy.")
    device = data.get("device") if isinstance(data.get("device"), dict) else {}
    name = str(device.get("name") or "")[:120] or "Restored computer"
    os_name = str(device.get("os") or "")[:120]
    when = restored_at if isinstance(restored_at, (int, float)) and restored_at > 0 else time.time()
    with _sync_lock:
        with _peer_lock:
            old = cfg["peers"].get(pid)
            if old is not None and not old.get("restored"):
                raise ValueError(f"{old.get('name') or name} is connected in Your devices, "
                                 "so its history is already here.")
            cfg["peers"][pid] = {"name": name, "os": os_name, "app": data.get("app"),
                                 "added": (old or {}).get("added") or time.time(),
                                 "restored": when, "error": None}
            _save_peer_cfg()
        _store_mirror(pid, data)
    notify_refresh()
    return pid


def _store_mirror(pid, data):
    m = {"cache_version": data["cache_version"], "device": data.get("device") or {},
         "app": data.get("app"), "pulled_at": time.time(), "files": data["files"]}
    os.makedirs(PEER_DIR, exist_ok=True)
    tmp = _mirror_path(pid) + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(m, f)
    os.replace(tmp, _mirror_path(pid))
    _set_mirror(pid, m)


def _pull_any(p, etag, timeout=30, deadline=None):
    """_pull, trying the address that last worked, then the one the user typed,
    then the others the device said it answers on. An IP changes when the router
    hands out a new one, and a .local name sometimes fails to resolve, so one of
    the others often still works. Past `deadline` (time.time()) no further address
    is tried."""
    tried, first = [], None
    for a in [p.get("last_addr"), p.get("addr")] + list(p.get("alts") or []):
        k = _addr_key(a)
        if not k or k in tried:
            continue
        left = timeout if deadline is None else min(timeout, deadline - time.time())
        if left <= 0.2:
            break
        tried.append(k)
        try:
            data, etag, alts = _pull(a, p.get("code"), etag, timeout=left)
        except _Unreachable as e:
            first = first or e
            continue
        p.update(last_addr=k, alts=alts or p.get("alts") or [])
        return data, etag
    if first and len(tried) > 1:
        raise _Unreachable(f"{first} Also tried {', '.join(tried[1:])}.")
    raise first or ValueError("This device has no address saved. Disconnect and connect again.")


def _sync_peer(pid, timeout=30, deadline=None):
    """Pull one connected device. Call with _sync_lock held."""
    p = _peer_cfg()["peers"].get(pid)
    if p is None or p.get("restored"):         # a restored copy has no address
        return
    p["last_try"] = time.time()
    try:
        data, etag = _pull_any(p, p.get("etag") if pid in _peer["mirrors"] else None,
                               timeout=timeout, deadline=deadline)
        if data is not None:
            if data["device_id"] != pid:
                raise ValueError("A different device now answers at that address. "
                                 "Disconnect this one and connect again.")
            dev = data.get("device") or {}
            p.update(name=dev.get("name") or p.get("name"), os=dev.get("os") or p.get("os"),
                     app=data.get("app"))
            _store_mirror(pid, data)
        p.update(etag=etag, last_ok=time.time(), error=None)
    except ValueError as e:
        p["error"] = str(e)
    with _peer_lock:
        _save_peer_cfg()


def sync_peers_now(budget=None, per_address=4.0):
    """Pull every connected device once more, within `budget` seconds in all, so a
    view made right now (Replay) includes their latest days. A device that doesn't
    answer in time keeps its last copy and its error says so."""
    deadline = time.time() + (REPLAY_PEER_BUDGET if budget is None else budget)
    for pid in list(_peer_cfg()["peers"]):
        left = deadline - time.time()
        if left <= 0.2 or not _sync_lock.acquire(timeout=left):
            break
        try:
            _sync_peer(pid, timeout=per_address, deadline=deadline)
        except Exception as e:                 # one bad pull never stops Replay
            sys.stderr.write(f"[devices] pulling {pid} for Replay: {e}\n")
        finally:
            _sync_lock.release()


def peer_puller(stopping=None):
    while True:
        for pid in list(_peer_cfg()["peers"]):
            try:
                with _sync_lock:
                    _sync_peer(pid)
            except Exception as e:             # never let one bad pull stop the loop
                sys.stderr.write(f"[devices] pulling {pid}: {e}\n")
        if stopping is None:
            time.sleep(PEER_PULL_EVERY)
        elif stopping.wait(PEER_PULL_EVERY):
            return


def devices_status():
    cfg = _peer_cfg()
    share = cfg["share"]
    with _peer_lock:
        sharing = bool(_peer["server"])
        by = sorted(({"ip": ip, **v} for ip, v in _peer["pulled_by"].items()),
                    key=lambda x: -x["at"])
        peers = [{"id": pid, "name": p.get("name") or "Other device", "os": p.get("os") or "",
                  "addr": p.get("addr"), "app": p.get("app"), "last_ok": p.get("last_ok"),
                  # set only when it answered somewhere other than the address typed
                  "via": (p.get("last_addr") if p.get("last_addr")
                          and p.get("last_addr") != _addr_key(p.get("addr")) else None),
                  "last_try": p.get("last_try"), "error": p.get("error"),
                  "logs": len(_peer["mirrors"].get(pid) or {}), "shown": pid in _peer["mirrors"],
                  "restored": p.get("restored")}
                 for pid, p in cfg["peers"].items()]
        err = _peer["share_error"]
    return {"this": {"id": cfg["device_id"], "name": DEVICE["name"], "os": DEVICE["os"],
                     "addresses": _lan_addrs() if sharing else [],
                     "port": int(share.get("port") or PEER_PORT), "sharing": sharing,
                     "code": share.get("code") if sharing else None, "error": err,
                     "pulled_by": by, "platform": ("windows" if IS_WINDOWS else "macos"
                                                   if sys.platform == "darwin" else "linux")},
            "peers": peers, "pull_every": PEER_PULL_EVERY}


def devices_action(body):
    act = body.get("action")
    cfg = _peer_cfg()
    if act == "share":
        on = bool(body.get("on"))
        with _peer_lock:
            if on and not cfg["share"].get("code"):
                cfg["share"]["code"] = _new_code()
            cfg["share"]["on"] = on
            _save_peer_cfg()
        if not on:
            _share_stop()
        elif not _share_start():
            with _peer_lock:
                cfg["share"]["on"] = False
                _save_peer_cfg()
            raise ValueError(_peer["share_error"])
    elif act == "new_code":
        # every device connected with the old code loses access until it reconnects
        with _peer_lock:
            cfg["share"]["code"] = _new_code()
            _save_peer_cfg()
    elif act == "connect":
        addr, code = str(body.get("address") or "").strip(), body.get("code")
        if not addr:
            raise ValueError("Enter the other device's address.")
        if not _norm_code(code):
            raise ValueError("Enter the pairing code shown on the other device.")
        with _sync_lock:
            data, etag, alts = _pull(addr, code)
            pid = data["device_id"]
            if pid == cfg["device_id"]:
                raise ValueError("That's this device. Enter the address of your other one.")
            dev = data.get("device") or {}
            now = time.time()
            with _peer_lock:
                cfg["peers"][pid] = {"addr": addr, "code": _norm_code(code),
                                     "name": dev.get("name"), "os": dev.get("os"),
                                     "app": data.get("app"), "added": now, "last_ok": now,
                                     "last_try": now, "etag": etag, "error": None,
                                     "last_addr": _addr_key(addr), "alts": alts}
                _save_peer_cfg()
            _store_mirror(pid, data)
    elif act == "disconnect":
        pid = str(body.get("id") or "")
        with _sync_lock, _peer_lock:
            if pid not in cfg["peers"]:
                raise ValueError("That device isn't connected.")
            del cfg["peers"][pid]
            _peer["mirrors"].pop(pid, None)
            _save_peer_cfg()
            try:
                os.remove(_mirror_path(pid))
            except FileNotFoundError:
                pass
    elif act == "sync":
        with _sync_lock:
            for pid in list(cfg["peers"]):
                _sync_peer(pid)
    else:
        raise ValueError("unknown action")
    return devices_status()


def _zero():
    return {"in": 0, "out": 0, "cr": 0, "cc": 0, "cc5": 0, "cc1": 0, "reason": 0,
            "asst": 0, "user": 0, "req": 0, "tools": 0, "prem": 0.0, "cost": 0.0,
            "active": 0.0, "ws": 0}


# The free app asks for a GitHub star once: on the third day its dashboard is opened
# on this machine, and never again after either button. Only the free app's own
# launch (main) turns it on; Pro imports this module, never calls main, and never
# asks. The few dates it needs sit beside the other private native files, never in
# the ledger, health, or a peer export.
STAR_PROMPT = False
STAR_PROMPT_DAYS = 3
STAR_PROMPT_FILE = "star-prompt.json"


def star_prompt(action, today=None):
    """POST /api/star-prompt. "seen" counts today and says whether to ask; "done" stops asking for good."""
    if action not in ("seen", "done"):
        raise ValueError("Invalid star prompt action.")
    if not STAR_PROMPT:
        return {"show": False}
    state = N._read(STAR_PROMPT_FILE)
    days = [d for d in state.get("days", []) if isinstance(d, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d)]
    days = sorted(set(days))[:STAR_PROMPT_DAYS]
    done = state.get("done") is True
    day = (today or _dt.date.today()).isoformat()
    try:
        if action == "done":
            if not done:
                N._write(STAR_PROMPT_FILE, {"days": days, "done": True})
            return {"show": False}
        if not done and day not in days and len(days) < STAR_PROMPT_DAYS:
            days.append(day)
            N._write(STAR_PROMPT_FILE, {"days": days, "done": False})
    except OSError as error:
        # A request that couldn't be remembered as answered would come back, so don't ask at all.
        sys.stderr.write(f"[star prompt] couldn't save its state: {type(error).__name__}\n")
        return {"show": False}
    return {"show": not done and len(days) >= STAR_PROMPT_DAYS}


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, name, ctype):
        path = os.path.join(HERE, name)
        if not os.path.exists(path):
            self._send(404, "not found", "text/plain")
            return
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype)

    def _static(self, route):
        """Serve static/* — the split frontend (css/js). Path-traversal guarded."""
        rel = route[len("/static/"):]
        base = os.path.join(HERE, "static")
        path = os.path.normpath(os.path.join(base, rel))
        if not path.startswith(base + os.sep) or not os.path.isfile(path):
            self._send(404, "not found", "text/plain")
            return
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith(("javascript", "json")):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype)

    def do_GET(self):
        if not self._origin_ok(page=True):
            self._send(403, json.dumps({"error": "cross-site request refused"}))
            return
        route = self.path.split("?")[0]
        if route in ("/", "/index.html"):
            self._file("index.html", "text/html; charset=utf-8")
        elif route == "/api/health":
            self._send(200, json.dumps({
                "service": "agent-telemetry",
                "version": VERSION.get("describe") or VERSION.get("commit") or "development",
                "ready": not bool(_meta.get("building")),
                "building": bool(_meta.get("building")),
                "pid": os.getpid(),
            }))
        elif route == "/api/native":
            self._send(200, json.dumps(N.status()))
        elif route == "/api/native-activity":
            if not self._loopback_client():
                self._send(403, json.dumps({"error": "recent session details are available only on this machine"}))
                return
            try:
                self._send(200, json.dumps(build_native_activity(), allow_nan=False))
            except Exception:
                self._send(500, json.dumps({"error": "Recent session activity is temporarily unavailable."}))
        elif route == "/api/sync":
            self._send(200, json.dumps(refresh_sync()))
        elif route == "/api/accounts":
            self._send(200, json.dumps(self._account_payload()))
        elif route == "/api/claude-statusline":
            # The settings path and the commands are this machine's own; nobody else sees them.
            if not self._loopback_client():
                self._send(403, json.dumps({"error": "Claude's status line can be changed only on this machine"}))
                return
            self._send(200, json.dumps(A.statusline_status(detail=True)))
        elif route == "/api/update":
            # What a one-click update is doing (app_update.py); no network.
            if not self._loopback_client():
                self._send(403, json.dumps({"error": "updates are available only on this machine"}))
                return
            self._send(200, json.dumps({"install": UPDATER.snapshot()}))
        elif route == "/api/release-notes":
            if not self._loopback_client():
                self._send(403, json.dumps({"error": "release notes are available only on this machine"}))
                return
            try:
                self._send(200, json.dumps(_release_notes_status(), allow_nan=False))
            except Exception:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": "Release notes are temporarily unavailable."}))
        elif route == "/api/backups":
            self._send(200, json.dumps(backup_status()))
        elif route == "/api/diagnostics":
            self._send(200, json.dumps(build_diagnostics()))
        elif route == "/api/editor":
            if not self._loopback_client():
                self._send(403, json.dumps({"error": "editor details are available only on this machine"}))
                return
            try:
                result = build_editor_snapshot(urllib.parse.urlsplit(self.path).query)
                self._send(200, json.dumps(result, allow_nan=False))
            except ValueError:
                self._send(400, json.dumps({"error": "Invalid editor scope, range or roots."}))
            except Exception:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": "Editor usage is temporarily unavailable."}))
        elif route == "/api/session-timeline":
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            try:
                result = build_session_timeline(*(query.get(k, [""])[0] for k in ("device", "source", "id")),
                                                date_from=query.get("from", [None])[0], date_to=query.get("to", [None])[0],
                                                view=query.get("view", ["all"])[0])
                self._send(200, json.dumps(result))
            except ValueError as error:
                self._send(400, json.dumps({"error": str(error)}))
            except OSError:
                self._send(200, json.dumps({"available": False, "events": [], "truncated": False,
                                           "detail": "The source log could not be read."}))
        elif route == "/api/summary":
            try:
                self._send(200, client_snapshot()[1])
            except Exception as e:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": str(e)}))
        elif route == "/chart.js":
            self._file("chart.umd.min.js", "application/javascript")
        elif route == "/manifest.json":
            self._file("manifest.json", "application/manifest+json; charset=utf-8")
        elif route == "/sw.js":
            self._file("sw.js", "application/javascript; charset=utf-8")
        elif route.startswith("/static/"):
            self._static(route)
        elif route == "/api/storage":
            try:
                self._send(200, json.dumps(build_storage()))
            except Exception as e:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": str(e)}))
        elif route == "/api/local-servers":
            if not self._loopback_client():
                self._send(403, json.dumps({"error": "local server details are available only on this machine"}))
                return
            try:
                self._send(200, json.dumps(LocalServerInventory(DATA_DIR).snapshot()))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}))
        elif route == "/api/refresh":
            self._send(405, json.dumps({"error": "use POST with a JSON body"}))
        elif route == "/api/data":
            try:
                self._send(200, client_snapshot()[0])
            except Exception as e:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": str(e)}))
        elif route == "/api/replay":
            try:
                self._send(200, json.dumps(build_replay(), allow_nan=False))
            except Exception as e:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": "Replay couldn't be prepared: " + type(e).__name__}))
        elif route == "/api/devices":
            try:
                self._send(200, json.dumps(devices_status()))
            except Exception as e:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": str(e)}))
        elif route == "/api/settings":
            try:
                self._send(200, json.dumps(build_settings()))
            except Exception as e:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": str(e)}))
        else:
            self._send(404, "not found", "text/plain")

    def _link_to_page(self):
        """Someone following a link from another site to the dashboard itself: a top-level load of the page.

        The browser shows that page to the person; no other site can read it, frame it or post through it.
        Everything the page then asks for is same-origin and keeps every check. Asked only from do_GET."""
        route = self.path.split("?")[0]
        return (route in ("/", "/index.html")
                and (self.headers.get("Sec-Fetch-Mode") or "").strip().lower() == "navigate"
                and (self.headers.get("Sec-Fetch-Dest") or "").strip().lower() == "document")

    def _origin_ok(self, page=False):
        """Pin every dashboard request to this listener, including private GETs.

        `page`: a link from another site may open the dashboard page (`_link_to_page`), never anything else."""
        server_address = getattr(getattr(self, "server", None), "server_address", None)
        listen_port = (server_address[1] if isinstance(server_address, tuple) and len(server_address) > 1
                       else BIND["port"])
        try:
            authority = urllib.parse.urlsplit("//" + (self.headers.get("Host") or ""))
            host, port = authority.hostname, authority.port
        except ValueError:
            return False
        if (authority.username is not None or authority.path or authority.query or authority.fragment):
            return False
        bound = str(BIND["host"]).strip().lower()
        allowed_hosts = {"127.0.0.1", "localhost", "::1", "0.0.0.0", bound}
        if bound in ("0.0.0.0", "::"):
            allowed_hosts.update(str(x).lower() for x in _lan_addrs())
        if not host or host.lower() not in allowed_hosts:
            return False
        if port is not None and port != listen_port:
            return False
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site and site not in ("same-origin", "none") and not (page and self._link_to_page()):
            return False
        origin = self.headers.get("Origin")
        if origin:
            try:
                parsed = urllib.parse.urlsplit(origin)
                origin_port = parsed.port or (443 if parsed.scheme == "https" else 80)
            except ValueError:
                return False
            if (parsed.scheme not in ("http", "https") or parsed.hostname != host
                    or origin_port != listen_port or parsed.path not in ("", "/")
                    or parsed.query or parsed.fragment or parsed.username is not None):
                return False
        return True

    def _csrf_ok(self):
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        return ctype == "application/json" and self._origin_ok()

    def _account_payload(self):
        payload = build_account_payload()
        # Whether "Connect Claude's status line" applies; only this machine can change it.
        if self._loopback_client():
            payload["claude_statusline"] = A.statusline_status()
        return payload

    def _loopback_client(self):
        try:
            return ipaddress.ip_address(self.client_address[0]).is_loopback
        except (ValueError, TypeError):
            return False

    def _discard_small_post_body(self):
        """Avoid a TCP reset when rejecting a small, separately sent body.

        Never parse rejected JSON or wait indefinitely for an untrusted sender.
        Unknown, oversized and transfer-encoded requests still close directly.
        """
        if self.headers.get("Transfer-Encoding"):
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            return
        if not 0 < length <= 16384:
            return
        previous_timeout = self.connection.gettimeout()
        deadline = time.monotonic() + 0.2
        try:
            while length:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                self.connection.settimeout(remaining)
                chunk = self.rfile.read1(length)
                if not chunk:
                    return
                length -= len(chunk)
        except (OSError, ValueError):
            return
        finally:
            self.connection.settimeout(previous_timeout)

    def do_POST(self):
        route = self.path.split("?")[0]
        local_server_routes = {
            "/api/local-servers/stop",
            "/api/local-servers/configure",
            "/api/local-servers/pin",
            "/api/local-servers/start",
            "/api/local-servers/restart",
        }
        if route == "/api/replay/save":
            # It writes a file into this machine's Downloads, so only this machine's
            # own page may ask, through the usual JSON guard.
            if not self._loopback_client():
                self._discard_small_post_body()
                self._send(403, json.dumps({"error": "Replay files are saved only on this machine"}))
                return
            if not self._csrf_ok():
                self._discard_small_post_body()
                self._send(403, json.dumps({"error": "cross-site request refused"}))
                return
            try:
                raw_length = self.headers.get("Content-Length", "") or ""
                if self.headers.get("Transfer-Encoding") or not raw_length.isascii() or not raw_length.isdecimal():
                    raise ValueError("invalid request body length")
                length = int(raw_length)
                limit = (RP.SAVE_LIMIT * 4) // 3 + 4096
                if not 0 < length <= limit:
                    self._send(413, json.dumps({"error": "That file is too large to save."}))
                    return
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("expected a JSON object")
            except (ValueError, UnicodeDecodeError):
                self._send(400, json.dumps({"error": "invalid JSON body"}))
                return
            try:
                if set(body) != {"name", "data"} or not isinstance(body.get("data"), str):
                    raise ValueError("Invalid Replay save request.")
                try:
                    data = base64.b64decode(body["data"], validate=True)
                except (binascii.Error, ValueError):
                    raise ValueError("That isn't a finished Replay file.") from None
                saved = RP.save_file(body.get("name"), data)
                result = {"ok": True, "name": os.path.basename(saved), "folder": os.path.dirname(saved)}
                self._send(200, json.dumps(result))
            except ValueError as e:
                self._send(400, json.dumps({"error": str(e)}))
            except OSError as e:
                self._send(500, json.dumps({"error": "Couldn't save the file: " + (e.strerror or type(e).__name__)}))
            return
        if route in ("/api/settings", "/api/cache", "/api/update", "/api/devices", "/api/refresh", "/api/native", "/api/shutdown", "/api/sync", "/api/session-name", "/api/accounts", "/api/backups", "/api/release-notes", "/api/star-prompt", "/api/claude-statusline") or route in local_server_routes:
            if route in local_server_routes and not self._loopback_client():
                self._discard_small_post_body()
                self._send(403, json.dumps({"error": "local servers can be managed only on this machine"}))
                return
            if route == "/api/release-notes" and not self._loopback_client():
                self._discard_small_post_body()
                self._send(403, json.dumps({"error": "release notes are available only on this machine"}))
                return
            if route == "/api/star-prompt" and not self._loopback_client():
                self._discard_small_post_body()
                self._send(403, json.dumps({"error": "only this machine's own dashboard asks for a star"}))
                return
            # It edits Claude Code's own settings file, so only this machine may ask.
            if route == "/api/claude-statusline" and not self._loopback_client():
                self._discard_small_post_body()
                self._send(403, json.dumps({"error": "Claude's status line can be changed only on this machine"}))
                return
            # Updating replaces this installation; like GET /api/update, only this machine may ask.
            if route == "/api/update" and not self._loopback_client():
                self._discard_small_post_body()
                self._send(403, json.dumps({"error": "updates can be managed only on this machine"}))
                return
            if not self._csrf_ok():
                self._discard_small_post_body()
                self._send(403, json.dumps({"error": "cross-site request refused"}))
                return
            try:
                raw_length = self.headers.get("Content-Length", "0") or "0"
                if route == "/api/release-notes":
                    if (self.headers.get("Transfer-Encoding") or not raw_length.isascii()
                            or not raw_length.isdecimal()):
                        raise ValueError("invalid request body length")
                    length = int(raw_length)
                    if length <= 0:
                        raise ValueError("invalid request body length")
                    if length > 16384:
                        self._send(413, json.dumps({"error": "request body exceeds the 16 KiB limit"}))
                        return
                else:
                    length = int(raw_length)
                if length < 0 or ((route in local_server_routes or route in ("/api/star-prompt", "/api/claude-statusline")) and length > 16384):
                    raise ValueError("invalid body length")
            except ValueError:
                self._send(400, json.dumps({"error": "invalid request body length"}))
                return
            raw = self.rfile.read(length) if length else b"{}"
            try:
                if route == "/api/release-notes":
                    def unique_pairs(items):
                        value = {}
                        for key, item in items:
                            if key in value:
                                raise ValueError("duplicate JSON key")
                            value[key] = item
                        return value

                    def reject_constant(_value):
                        raise ValueError("invalid JSON number")

                    body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs,
                                      parse_constant=reject_constant)
                else:
                    body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("expected a JSON object")
            except Exception:
                self._send(400, json.dumps({"error": "invalid JSON body"}))
                return
            try:
                if route == "/api/release-notes":
                    action = body.get("action")
                    expected = ({"action", "claim"} if action == "shown"
                                else {"action", "channel"} if action == "channel" else {"action"})
                    if action not in ("claim", "shown", "check", "channel") or set(body) != expected:
                        raise ValueError("Invalid release notes action or request fields.")
                    if action == "shown":
                        claim = body.get("claim")
                        if not isinstance(claim, str) or not re.fullmatch(r"[0-9a-f]{64}", claim):
                            raise ValueError("The release notes display claim is invalid or expired.")
                    service = RN.ReleaseNotes(APP_DIR, VERSION)
                    if action == "channel":
                        # Saves the pick only; what it offers shows at the next clicked check.
                        RN.set_channel(body.get("channel"))
                        result = service.status()
                    elif action == "claim":
                        result = service.claim()
                    elif action == "shown":
                        result = service.shown(body["claim"])
                    else:
                        result = service.check()
                elif route == "/api/accounts":
                    A.refresh_account(body.get("source"), body.get("confirmed"))
                    result = self._account_payload()
                elif route == "/api/backups":
                    try:
                        result = backup_action(body)
                    except OSError as error:
                        raise ValueError("Backup operation failed. Check free space and directory permissions, then retry.") from error
                elif route == "/api/session-name":
                    result = set_session_name(body)
                elif route == "/api/native":
                    result = N.action(body.get("enabled"))
                elif route == "/api/sync":
                    N.set_refresh_interval(body.get("seconds"))
                    notify_refresh()
                    result = refresh_sync()
                elif route == "/api/shutdown":
                    token = os.environ.get("AGENT_TELEMETRY_CONTROL_TOKEN")
                    if not token or not hmac.compare_digest(token, self.headers.get("X-AgentTelemetry-Control") or ""):
                        self._send(403, json.dumps({"error": "only the owning native app can stop this service"}))
                        return
                    self.server.stopping.set()
                    result = {"ok": True}
                elif route == "/api/refresh":
                    refresh(verbose=False)
                    notify_refresh()
                    result = {"ok": True, "meta": dict(_meta)}
                elif route == "/api/cache":
                    result = cache_action(body.get("action"))
                    notify_refresh()
                elif route == "/api/update":
                    action = body.get("action")
                    if action not in ("check", "apply", "install") or set(body) != {"action"}:
                        raise ValueError("unknown action")
                    if action == "install":
                        result = {"install": UPDATER.start()}
                    else:
                        result = update_action(action)
                    if action == "check":
                        result["release_notes"] = _release_notes_check()
                        if result.get("download_only"):
                            _offer_from_check(result["release_notes"])
                            result["install"] = UPDATER.snapshot()
                elif route == "/api/claude-statusline":
                    if set(body) != {"action", "signature", "confirmed"}:
                        raise ValueError("Invalid status-line request.")
                    result = A.change_statusline(body["action"], body["signature"], body["confirmed"])
                elif route == "/api/star-prompt":
                    if set(body) != {"action"}:
                        raise ValueError("Invalid star prompt request.")
                    result = star_prompt(body["action"])
                elif route == "/api/devices":
                    result = devices_action(body)
                    notify_refresh()
                elif route.startswith("/api/local-servers/"):
                    if route in ("/api/local-servers/start", "/api/local-servers/stop", "/api/local-servers/restart") and body.get("confirmed") is not True:
                        raise ValueError("Confirm this server action before continuing.")
                    inventory = LocalServerInventory(DATA_DIR)
                    if route == "/api/local-servers/stop":
                        result = inventory.stop(body.get("id"))
                    elif route == "/api/local-servers/configure":
                        result = inventory.configure(body.get("id"), body.get("command"), body.get("cwd"))
                    elif route == "/api/local-servers/pin":
                        result = inventory.set_pinned(body.get("id"), body.get("pinned"))
                    elif route == "/api/local-servers/start":
                        result = inventory.start(body.get("profileId"))
                    else:
                        result = inventory.restart(body.get("profileId"), body.get("serverId"))
                else:
                    result = save_claude_cleanup_days(body.get("cleanupPeriodDays"))
                self._send(200, json.dumps(result))
            except ValueError as e:
                self._send(400, json.dumps({"error": str(e)}))
            except Exception as e:
                import traceback; traceback.print_exc()
                self._send(500, json.dumps({"error": str(e)}))
        else:
            self._send(404, "not found", "text/plain")


class Server(ThreadingHTTPServer):
    # socketserver's default listen backlog is 5. A page load opens about seven
    # connections at once (page, Chart.js, three scripts, the stylesheet, the data),
    # so a burst could overflow it and the kernel reset one — a script that
    # silently failed to load ("heroHTML is not defined") once in a few dozen loads.
    request_queue_size = 128
    daemon_threads = True
    allow_reuse_port = False
    # Windows SO_REUSEADDR can let a second listener take the same port. The
    # ledger needs a single owner, so reserve the address exclusively there.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        # A browser tab closed/refreshed mid-response is normal traffic, not a
        # server fault — don't spam stderr with a traceback for it.
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


def background_refresher(interval, stopping=None):
    while True:
        if stopping is None:
            time.sleep(interval)
        elif stopping.wait(interval):
            return
        try:
            refresh(verbose=False)
        except Exception as e:
            sys.stderr.write(f"[refresh] {e}\n")


def main():
    global STAR_PROMPT
    # The free app's own launch: the dashboard, packages, native apps and the editor all start here.
    STAR_PROMPT = True
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7878)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--interval", type=int, default=20,
                    help="seconds between background incremental refreshes")
    ap.add_argument("--data-dir", help="directory for the usage cache and device-sharing state")
    ap.add_argument("--rebuild", action="store_true", help="ignore cache, full reparse")
    args = ap.parse_args()

    # Reserve the service port before loading, rebuilding or saving the shared
    # ledger. A second package/native launch must fail without becoming a second
    # writer; a separate "is this port free?" probe leaves a race before bind.
    try:
        srv = Server((args.host, args.port), Handler)
    except OSError as e:
        ap.error(f"cannot listen on {args.host}:{args.port}: {e}")

    stopping = threading.Event()
    srv.stopping = stopping
    loaded = False
    try:
        try:
            _configure_data_dir(args.data_dir)
        except OSError as e:
            ap.error(f"cannot use data directory: {e}")

        def _request_shutdown(signum, frame):
            stopping.set()

        signal.signal(signal.SIGTERM, _request_shutdown)
        signal.signal(signal.SIGINT, _request_shutdown)

        if args.rebuild and os.path.exists(CACHE_PATH):
            os.remove(CACHE_PATH)
        load_cache()
        loaded = True
        sys.stderr.write("[init] parsing local logs (first run reads everything, "
                         "incl. one large Codex log)...\n")
        refresh(verbose=True)
        sys.stderr.write(f"[init] {_meta['files']} files in {_meta['last_duration']:.1f}s\n")
        if stopping.is_set():
            return

        threading.Thread(target=background_refresher, args=(args.interval, stopping), daemon=True).start()

        # other devices: only if the user turned them on in Settings
        _load_mirrors()
        if _peer_cfg()["share"].get("on"):
            _share_start()
        threading.Thread(target=peer_puller, args=(stopping,), daemon=True).start()

        BIND.update(host=args.host, port=srv.server_port)
        url = f"http://{args.host}:{srv.server_port}"
        sys.stderr.write(f"\n  ✦ AgentTelemetry live at  {url}  ·  {DEVICE['name']}\n")
        sys.stderr.write(f"    refreshing every {args.interval}s · Ctrl-C to stop\n\n")
        srv.timeout = 0.5
        while not stopping.is_set():
            srv.handle_request()
    finally:
        stopping.set()
        try:
            if loaded:
                _share_stop()
                with _refresh_lock, _lock:
                    if not save_cache():
                        sys.stderr.write("[shutdown] cache flush failed; see the cache error above\n")
                sys.stderr.write("\nbye\n")
        finally:
            # Keep ownership through the final flush: another launcher may use
            # this same ledger as soon as the service port becomes available.
            srv.server_close()


if __name__ == "__main__":
    main()
