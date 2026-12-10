"""One-click updates, the Windows app's half (the service half is app_update.py).

The dashboard service has downloaded the release the user's own check offered and checked its size and SHA-256
against the release's checksums. The tray takes that request (native.take_update_request), checks the file again here
and starts the installer, detached and silent, from the updates folder; then the tray quits through its normal path.
The installer closes the app if it is still saving (it waits for the quit, never ends a process), upgrades the same
per-user installation in place, and opens the app again because of /RELAUNCH=1. Nothing runs from the installation
folder while it is replaced, so no file there is held open.

A failure leaves the installation as it was and goes back to the page as a short, static reason; the release page
still works. Standard library only; the process start is injected for tests.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

# Inno Setup: no wizard or message boxes, never a restart, no "This will install…" prompt. /RELAUNCH=1 opens the app
# when setup ends (a silent setup otherwise skips the [Run] entry that does).
INSTALLER_ARGUMENTS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/RELAUNCH=1")
LOG_NAME = "update-install.log"
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CHUNK_BYTES = 1024 * 1024

# What the page shows. Static: never a path or an exception's text.
INVALID = "The downloaded update didn't check out, so nothing was changed. Use the release page."
FAILED = "The update couldn't be started, so nothing was changed. Try again, or use the release page."
STILL_OPEN = "The update couldn't finish because the app stayed open. Try again, or use the release page."
NOT_OWNED = ("Another AgentTelemetry dashboard is running outside the app, so nothing was changed. "
             "Quit it, then try again.")


class UpdateFailed(Exception):
    """The update was not started; the message is safe to show."""


def supported(root):
    """An installation made by the installer (not a source checkout), which an installer can upgrade in place."""
    root = Path(root)
    return (sys.platform == "win32" and (root / "BUILD-INFO.json").is_file()
            and (root / "runtime" / "pythonw.exe").is_file()
            and (root / "windows" / "register_install.py").is_file())


def installer_name(tag):
    return "AgentTelemetry-%s-windows-x64-setup.exe" % tag[1:]


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def installer_for(request, updates):
    """The installer the service left in ``updates`` for ``request`` (from native.take_update_request), after
    resolving its path inside ``updates`` and hashing the file again. Raises UpdateFailed otherwise. The tray
    hashes again right before starting it (see ``start_installer``), so a swap between the two checks is caught."""
    folder = Path(updates).resolve()
    expected = folder / installer_name(request["tag"])
    path = Path(request["path"]).resolve()
    if os.path.normcase(str(path)) != os.path.normcase(str(expected)):
        raise UpdateFailed(INVALID)
    try:
        if not expected.is_file() or expected.parent.resolve() != folder or _sha256(path) != request["sha256"]:
            raise UpdateFailed(INVALID)
    except OSError as error:
        raise UpdateFailed(INVALID) from error
    return path


def start_installer(installer, log, popen=subprocess.Popen, sha256=None):
    """Start the installer, detached, so it outlives the tray; the caller quits next. When ``sha256`` is given the
    file is hashed again immediately before the start, so nothing changed since the first check can run."""
    if sha256 is not None:
        try:
            if _sha256(installer) != sha256:
                raise UpdateFailed(INVALID)
        except OSError as error:
            raise UpdateFailed(INVALID) from error
    try:
        popen([str(installer), *INSTALLER_ARGUMENTS, "/LOG=" + str(log)],
              creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, close_fds=True, cwd=str(Path(installer).parent),
              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        raise UpdateFailed(FAILED) from error
