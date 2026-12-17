"""One-click updates for the packaged apps: fetch the offered release for this computer and check it.

Only after the user presses Update, and only for a copy installed from a release (the macOS app or the Windows
installer) whose app is running and says it can install. This module:

1. reads that release from GitHub (the tag the user's own check offered, nothing from the request), finds the one
   file for this computer and the release's SHA256SUMS.txt; when GitHub's API refuses this network (it allows 60
   requests an hour per network without signing in), the same two files are found at their download addresses;
2. requires the checksum file, GitHub's own digest for the asset (when GitHub gives one) and the size to agree;
3. streams the file from GitHub's download hosts into the native support folder, bounded by its size, and keeps it
   only when its size and SHA-256 match;
4. hands it to the running app (native.request_update), which checks it again, quits, installs it and opens again.

Nothing here runs the file. A failure leaves nothing behind but a short, static reason, and the release page still
works. Standard library only; the release lookup, downloads and thread start are injected so tests never reach the
network.
"""

from __future__ import annotations

import hashlib
import http.client
import os
import platform as _platform
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

if __package__:
    from . import native
    from . import release_notes as RN
else:
    import native
    import release_notes as RN

UPDATES_DIR = "updates"
REPO_DOWNLOADS = "https://github.com/uttamdeb/agent-telemetry/releases/download/"
# github.com answers the release download with a redirect to one of these; no redirect may leave them.
DOWNLOAD_HOSTS = frozenset({"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"})
MAX_INSTALLER_BYTES = 512 * 1024 * 1024
MAX_SUMS_BYTES = 64 * 1024
READ_TIMEOUT_SECONDS = 60
# The app takes a request within a second or two; one still waiting after this went to an app that has closed.
TAKE_SECONDS = 30
# A taken request whose app never reports "installing" (it took it, then died silently): the old app is
# reopened, or the new one never appears. Give it a grace period, then a few silent minutes.
TAKEN_GRACE_SECONDS = 30
TAKEN_SILENT_SECONDS = 300
CHUNK_BYTES = 1024 * 1024
# The whole download, not one read: a host dripping bytes under READ_TIMEOUT_SECONDS must not hold the state.
DOWNLOAD_DEADLINE_SECONDS = 20 * 60
SUMS_NAME = "SHA256SUMS.txt"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SUMS_LINE = re.compile(r"([0-9a-f]{64})[ \t]+\*?([A-Za-z0-9._-]{1,128})")
_USER_AGENT = "AgentTelemetry-Update"

# What the page shows when preparing the update failed. Static: never a URL, path, code or exception text.
NOT_SUPPORTED = "This copy can't update itself. Use the release page."
NO_APP = "Open the AgentTelemetry app, then try again: it installs the update."
NOTHING_OFFERED = "Check for updates first."
NOT_FOR_THIS_COMPUTER = "This release has no download for this computer. Use the release page."
UNREACHABLE = "The update could not be reached. Check your connection and try again."
INTERRUPTED = "The download didn't finish. Check your connection and try again."
MISMATCH = "The download didn't match its checksum, so it wasn't kept. Try again."
APP_GONE = "The app closed before it could install the update. Open it and try again."
APP_SILENT = "The app didn't report the update. Open it and try again."
NOT_REOPENED = "The update didn't finish and the app hasn't opened again. Open it and try again, or use the release page."
FAILED = "The update couldn't be prepared. Try again, or use the release page."


class UpdateError(Exception):
    """A failure with the reason the page shows."""


class _Limited(UpdateError):
    """GitHub's API refused this network for now; its download hosts still answer."""


def asset_name(tag: str, system: str = sys.platform, machine: Optional[str] = None) -> Optional[str]:
    """The release file this computer installs from, as the release workflow names it, or None."""
    version = tag[1:] if tag.startswith("v") else tag
    arch = (machine if machine is not None else _platform.machine()).lower()
    if system == "darwin":
        suffix = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64"}.get(arch)
        return f"AgentTelemetry-{version}-macos-{suffix}.dmg" if suffix else None
    if system == "win32" and arch in ("amd64", "x86_64"):
        return f"AgentTelemetry-{version}-windows-x64-setup.exe"
    return None


def download_url_ok(url: Any) -> bool:
    """An https address on GitHub's download hosts, with no credentials or port of its own."""
    if not isinstance(url, str) or len(url) > 4096:
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (parts.scheme == "https" and (parts.hostname or "").lower() in DOWNLOAD_HOSTS and port in (None, 443)
            and parts.username is None and parts.password is None)


class _DownloadRedirects(urllib.request.HTTPRedirectHandler):
    """GitHub hands the file over from its download hosts; a redirect anywhere else is refused, not followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not download_url_ok(urllib.parse.urljoin(req.full_url, newurl)):
            raise urllib.error.HTTPError(req.full_url, code, "a redirect off GitHub's download hosts is refused",
                                         headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _DownloadRedirects(),
                                       urllib.request.HTTPSHandler(context=ssl.create_default_context()))


def download(url: str, path: Path, size: int, sha256: Optional[str], progress: Callable[[int], None]) -> str:
    """Stream ``url`` into ``path`` (through ``<path>.part``): exactly ``size`` bytes, with ``sha256`` when given.
    Returns the file's SHA-256; raises UpdateError and keeps nothing otherwise."""
    if not download_url_ok(url):
        raise UpdateError(UNREACHABLE)
    partial = path.with_name(path.name + ".part")
    request = urllib.request.Request(url, method="GET", headers={
        "Accept": "application/octet-stream", "User-Agent": _USER_AGENT})
    digest = hashlib.sha256()
    received = 0
    deadline = time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
    try:
        with _opener().open(request, timeout=READ_TIMEOUT_SECONDS) as response, open(partial, "wb") as out:
            if response.status != 200:
                raise UpdateError(UNREACHABLE)
            # read1 returns what one receive brings: read(n) keeps receiving until it has n bytes, so a host
            # dripping bytes would hold a single read, and the deadline check, for as long as it drips.
            read = getattr(response, "read1", None) or response.read
            while True:
                if time.monotonic() > deadline:
                    raise UpdateError(INTERRUPTED)
                chunk = read(CHUNK_BYTES)
                if not chunk:
                    break
                received += len(chunk)
                if received > size:
                    raise UpdateError(MISMATCH)
                digest.update(chunk)
                out.write(chunk)
                progress(received)
        if received != size:
            raise UpdateError(INTERRUPTED)
        if sha256 is not None and digest.hexdigest() != sha256:
            raise UpdateError(MISMATCH)
        os.replace(partial, path)
        return digest.hexdigest()
    except (OSError, http.client.HTTPException) as error:
        raise UpdateError(INTERRUPTED if received else UNREACHABLE) from error
    finally:
        try:
            partial.unlink()
        except FileNotFoundError:
            pass


def fetch_small(url: str, limit: int = MAX_SUMS_BYTES) -> bytes:
    """A small file from the release (its checksums), bounded by ``limit``."""
    if not download_url_ok(url):
        raise UpdateError(UNREACHABLE)
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": _USER_AGENT})
    try:
        with _opener().open(request, timeout=READ_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise UpdateError(UNREACHABLE)
            data = response.read(limit + 1)
    except (OSError, http.client.HTTPException) as error:
        raise UpdateError(UNREACHABLE) from error
    if len(data) > limit:
        raise UpdateError(MISMATCH)
    return data


def fetch_release(tag: str) -> dict:
    """The published release for ``tag`` from GitHub's API (never a draft)."""
    try:
        return RN._fetch_json(RN._API_ROOT + "/releases/tags/" + urllib.parse.quote(tag, safe=""))
    except RN._APIError as error:
        raise (_Limited if error.limited else UpdateError)(UNREACHABLE) from error


def download_size(url: str) -> int:
    """A release file's size from its download host, which answers a request for its first byte with the whole
    file's length. A draft's files aren't served there, so an answer also means the release is published."""
    if not download_url_ok(url):
        raise UpdateError(UNREACHABLE)
    request = urllib.request.Request(url, method="GET", headers={"Range": "bytes=0-0", "User-Agent": _USER_AGENT})
    try:
        with _opener().open(request, timeout=READ_TIMEOUT_SECONDS) as response:
            if response.status == 206:
                match = re.fullmatch(r"bytes 0-0/([0-9]{1,12})", (response.headers.get("Content-Range") or "").strip())
                size = int(match.group(1)) if match else None
            elif response.status == 200:    # a host that ignores the range sends the file: its length, unread
                length = (response.headers.get("Content-Length") or "").strip()
                size = int(length) if re.fullmatch(r"[0-9]{1,12}", length) else None
            else:
                size = None
    except urllib.error.HTTPError as error:
        raise UpdateError(NOT_FOR_THIS_COMPUTER if error.code == 404 else UNREACHABLE) from error
    except (OSError, http.client.HTTPException) as error:
        raise UpdateError(UNREACHABLE) from error
    if size is None or not 0 < size <= MAX_INSTALLER_BYTES:
        raise UpdateError(NOT_FOR_THIS_COMPUTER)
    return size


def release_from_downloads(tag: str, name: str, size_of: Callable[[str], int] = download_size) -> dict:
    """What ``release_file`` needs, from the release's download addresses instead of GitHub's API: the file for
    this computer with its size, and SHA256SUMS.txt. GitHub's own digest isn't known this way; the checksum file
    still has to agree with the download."""
    base = REPO_DOWNLOADS + urllib.parse.quote(tag, safe="") + "/"
    return {"tag_name": tag, "draft": False, "assets": [
        {"name": name, "browser_download_url": base + name, "size": size_of(base + name)},
        {"name": SUMS_NAME, "browser_download_url": base + SUMS_NAME},
    ]}


def parse_sums(raw: bytes) -> dict[str, str]:
    """``SHA256SUMS.txt``: file name -> SHA-256. A malformed or repeated line refuses the whole file."""
    try:
        text = raw.decode("utf-8", "strict")
    except UnicodeError as error:
        raise UpdateError(MISMATCH) from error
    sums: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _SUMS_LINE.fullmatch(line.strip())
        if match is None or match.group(2) in sums:
            raise UpdateError(MISMATCH)
        sums[match.group(2)] = match.group(1)
    return sums


def release_file(release: Any, tag: str, name: str) -> tuple[dict, Optional[str], str]:
    """``({name, size, url}, digest, sums_url)``: the asset ``name`` in a published, non-draft ``release`` for
    ``tag``, GitHub's SHA-256 for it (None when GitHub gives none) and the SHA256SUMS.txt asset's url. The url must be the release's own download address."""
    if (not isinstance(release, dict) or release.get("draft") is not False or release.get("tag_name") != tag
            or not isinstance(release.get("assets"), list)):
        raise UpdateError(NOT_FOR_THIS_COMPUTER)
    found, sums_url = None, None
    for item in release["assets"]:
        if not isinstance(item, dict):
            continue
        expected = REPO_DOWNLOADS + urllib.parse.quote(tag, safe="") + "/" + str(item.get("name"))
        if item.get("name") == name and item.get("browser_download_url") == expected:
            size = item.get("size")
            if type(size) is not int or not 0 < size <= MAX_INSTALLER_BYTES:
                raise UpdateError(NOT_FOR_THIS_COMPUTER)
            digest = item.get("digest")
            digest = digest[7:] if isinstance(digest, str) and digest.startswith("sha256:") else None
            if digest is not None and not _SHA256.fullmatch(digest):
                raise UpdateError(MISMATCH)
            found = ({"name": name, "size": size, "url": expected}, digest)
        elif item.get("name") == SUMS_NAME and item.get("browser_download_url") == expected:
            sums_url = expected
    if found is None or sums_url is None:
        raise UpdateError(NOT_FOR_THIS_COMPUTER)
    return found[0], found[1], sums_url


def _file_sha256(path: Path) -> Optional[str]:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _log(detail: str) -> None:
    """One short line on stderr: a class name or a fixed phrase, never a URL or path."""
    stream = sys.stderr
    if stream is None:
        return
    try:
        stream.write(f"[update] {detail}\n")
    except (OSError, ValueError):
        pass


class UpdateInstaller:
    """One download at a time, in a background thread, with a snapshot for the page."""

    def __init__(self, *, packaged: Callable[[], bool], state_dir: Optional[Path] = None,
                 lookup: Callable[[str], dict] = fetch_release, fetch: Callable[[str], bytes] = fetch_small,
                 fallback: Callable[[str, str], dict] = release_from_downloads,
                 download: Callable[..., str] = download, name_for: Callable[[str], Optional[str]] = asset_name,
                 handover: Callable[[str, str, str], Any] = native.request_update,
                 app_ready: Callable[[], bool] = native.update_supported,
                 report: Callable[[], dict] = native.update_report,
                 withdraw: Callable[..., bool] = native.withdraw_update_request,
                 pending: Callable[[], dict] = native.update_request,
                 running: Callable[[], dict] = native.status,
                 clock: Callable[[], float] = time.time,
                 start_thread: Optional[Callable[[Callable[[], None]], None]] = None) -> None:
        self._packaged = packaged
        self._state_dir = state_dir
        self._lookup, self._fetch, self._download, self._name_for = lookup, fetch, download, name_for
        self._fallback = fallback
        self._handover, self._app_ready, self._report = handover, app_ready, report
        self._withdraw, self._clock = withdraw, clock
        self._pending, self._running = pending, running
        self._start_thread = start_thread or (
            lambda target: threading.Thread(target=target, name="update-download", daemon=True).start())
        self._lock = threading.Lock()
        self._offer: Optional[str] = None
        self._state: dict[str, Any] = {"state": "idle"}

    @property
    def _dir(self) -> Path:
        return (self._state_dir if self._state_dir is not None else native.support_dir()) / UPDATES_DIR

    def supported(self) -> bool:
        """This copy can install an offered release from the app (whether an app is open is checked on Update)."""
        return bool(self._packaged()) and self._name_for("v0.0.0") is not None

    def offer(self, tag: Optional[str]) -> None:
        """The release the user's own check offered (None when it offered nothing). Update installs only this."""
        with self._lock:
            self._offer = tag if isinstance(tag, str) and native._UPDATE_TAG.fullmatch(tag) else None

    def snapshot(self) -> dict[str, Any]:
        """``install`` in ``GET /api/update``: ``state`` idle | downloading | installing | failed, the ``version``,
        ``progress`` (0 to 1 while downloading), ``app`` (an app that installs is open) and the ``error`` to show."""
        with self._lock:
            state = dict(self._state)
        if state["state"] == "installing":
            report = self._report()
            failed = None
            if report.get("state") == "failed" and report.get("time", 0) >= state.get("since", 0):
                failed = report.get("error") if isinstance(report.get("error"), str) else FAILED
            elif not report:
                elapsed = self._clock() - state.get("since", 0)
                request_id = state.get("request_id")
                pending = self._pending()
                if not pending and elapsed > TAKEN_GRACE_SECONDS:
                    # The file is gone: the app took it but never reported. Gone app -> APP_GONE; a running
                    # but silent one gets several minutes before APP_SILENT.
                    if not self._running().get("running"):
                        failed = APP_GONE
                    elif elapsed > TAKEN_SILENT_SECONDS:
                        failed = APP_SILENT
                elif pending and pending.get("id") == request_id and elapsed > TAKE_SECONDS and self._withdraw(request_id):
                    failed = APP_GONE
            elif report.get("state") == "installing" and report.get("time", 0) >= state.get("since", 0) \
                    and self._clock() - report.get("time", 0) > TAKEN_SILENT_SECONDS and not self._running().get("running"):
                # The app said it was installing, then no app came back for minutes: an installer that failed
                # after the app quit. Without this the state stays "installing" and refuses every retry.
                failed = NOT_REOPENED
            if failed is not None:
                with self._lock:
                    # Re-check under the lock: a newer download/install started meanwhile must not be overwritten.
                    if self._state.get("state") == "installing" and self._state.get("version") == state.get("version") \
                            and self._state.get("since") == state.get("since"):
                        self._state = {"state": "failed", "version": state.get("version"), "error": failed}
                        state = dict(self._state)
                    else:
                        state = dict(self._state)
        supported = self.supported()
        return {"supported": supported, "app": bool(supported and self._app_ready()), "state": state["state"],
                "version": state.get("version"), "progress": state.get("progress"),
                "error": state.get("error") if state["state"] == "failed" else None}

    def start(self) -> dict[str, Any]:
        """Begin preparing the offered release; a second press while it runs changes nothing."""
        with self._lock:
            if self._state["state"] not in ("downloading", "installing"):
                tag = self._offer
                if not self.supported():
                    self._state = {"state": "failed", "error": NOT_SUPPORTED}
                elif tag is None:
                    self._state = {"state": "failed", "error": NOTHING_OFFERED}
                elif not self._app_ready():
                    self._state = {"state": "failed", "version": tag, "error": NO_APP}
                else:
                    self._state = {"state": "downloading", "version": tag, "progress": 0.0}
                    self._start_thread(lambda: self._run(tag))
        return self.snapshot()

    def _run(self, tag: str) -> None:
        try:
            path, sha256 = self._prepare(tag)
            since = self._clock()
            handed = self._handover(str(path), sha256, tag)
            # Older handover callables return a bool; the real one returns the request id.
            if not handed:
                raise UpdateError(APP_GONE)
            request_id = handed if isinstance(handed, str) else None
        except UpdateError as error:
            self._set({"state": "failed", "version": tag, "error": str(error)})
            return
        except Exception as error:  # a background download must never end the service; the class is logged
            _log(f"{type(error).__name__} preparing the update")
            self._set({"state": "failed", "version": tag, "error": FAILED})
            return
        self._set({"state": "installing", "version": tag, "progress": 1.0, "since": since,
                   "request_id": request_id})

    def _prepare(self, tag: str) -> tuple[Path, str]:
        name = self._name_for(tag)
        if name is None:
            raise UpdateError(NOT_SUPPORTED)
        try:
            release = self._lookup(tag)
        except _Limited:
            release = self._fallback(tag, name)
        file, digest, sums_url = release_file(release, tag, name)
        expected = parse_sums(self._fetch(sums_url)).get(name)
        if expected is None or (digest is not None and digest != expected):
            raise UpdateError(MISMATCH)
        folder = self._dir
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._clear(folder, keep=name)
        path = folder / name
        if path.is_file() and path.stat().st_size == file["size"] and _file_sha256(path) == expected:
            return path, expected
        size = file["size"]
        self._download(file["url"], path, size, expected,
                       lambda received: self._set_progress(min(received / size, 1.0)))
        return path, expected

    def _set(self, state: dict[str, Any]) -> None:
        with self._lock:
            self._state = state

    def _set_progress(self, value: float) -> None:
        with self._lock:
            if self._state["state"] == "downloading":
                self._state = {**self._state, "progress": round(value, 3)}

    @staticmethod
    def _clear(folder: Path, keep: Optional[str]) -> None:
        """Removes earlier downloads (and partial ones), except ``keep``. Best effort: a file in use stays."""
        try:
            entries = list(folder.iterdir())
        except OSError:
            return
        for entry in entries:
            if entry.name == keep or not entry.is_file():
                continue
            try:
                entry.unlink()
            except OSError:
                pass
