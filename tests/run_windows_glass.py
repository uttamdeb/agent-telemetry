"""Exercise the actual tray dashboard against invented data on Windows 11.

Run: python tests/run_windows_glass.py --screenshots <outside the checkout>
"""

import argparse
import ctypes as C
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_windows_native import W, pump, screenshot, w

import local_servers_windows as windows_process
import preview_subagents as preview
from windows import glass_window as glass, webview2
from windows.tray import Tray


@contextmanager
def fixture_directory():
    temporary = tempfile.TemporaryDirectory(prefix="at-glass-fixtures-")
    try:
        yield temporary.name
    finally:
        # Chromium may briefly retain its profile lock after the controller closes.
        for attempt in range(21):
            try:
                temporary.cleanup()
                break
            except PermissionError:
                if attempt == 20:
                    raise
                time.sleep(0.5)


def wait_for(condition, description, *, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pump()
        if condition():
            return
    raise AssertionError(description)


def script(app, source, *, timeout=20):
    result = []

    def complete(hr, value):
        result.append((hr, value))

    view = app.dashboard.webview
    view._with_callback(
        "49511172-cc67-4bca-9923-137112f4c4cc", (C.c_long, W.LPCWSTR), complete,
        lambda callback: webview2._hr(view.core, 29, "ExecuteScript",
                                     (W.LPCWSTR, C.c_void_p), source, callback))
    wait_for(lambda: result, "Dashboard script did not finish", timeout=timeout)
    hr, value = result[0]
    webview2.check(hr, "Run dashboard fixture script")
    return json.loads(value)


def _command_arguments(command):
    parse = w.api(w.S, "CommandLineToArgvW", C.POINTER(W.LPWSTR), W.LPCWSTR, C.POINTER(C.c_int))
    free = w.api(w.K, "LocalFree", W.HANDLE, C.c_void_p)
    count = C.c_int()
    pointer = parse(command, C.byref(count))
    if not pointer:
        raise C.WinError(C.get_last_error())
    try:
        return pointer[:count.value]
    finally:
        free(pointer)


def _fixture_processes(dashboard, root):
    profile = dashboard.data_dir.resolve()
    if profile != root / "dashboard-webview" or not root.name.startswith("at-glass-fixtures-"):
        raise RuntimeError("Crash testing requires this harness's temporary dashboard profile")
    browser_pid = W.DWORD()
    webview2._hr(dashboard.webview.core, 37, "get_BrowserProcessId",
                 (C.POINTER(W.DWORD),), C.byref(browser_pid))
    pid = browser_pid.value
    if not pid:
        raise RuntimeError("The fixture returned no WebView2 browser PID")
    # Limit enumeration to the browser PID supplied by this controller and its
    # immediate WebView2 children. Use an exact profile argument even for that PID.
    command = (
        f"Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe' AND "
        f"(ProcessId={pid} OR ParentProcessId={pid})\" | "
        "Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine,"
        "@{n='Started';e={$_.CreationDate.ToFileTimeUtc()}} | ConvertTo-Json -Compress"
    )
    output = subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                     timeout=10)
    entries = json.loads(output.decode("oem"))
    if isinstance(entries, dict):
        entries = [entries]
    browsers, renderers = [], []
    for entry in entries:
        if not entry["CommandLine"] or not entry["ExecutablePath"]:
            continue
        args = _command_arguments(entry["CommandLine"])
        roots = [Path(arg.partition("=")[2]).resolve() for arg in args
                 if arg.startswith("--user-data-dir=")]
        if not roots or roots[0] not in (profile, profile / "EBWebView"):
            continue
        if entry["ProcessId"] == pid and not any(arg.startswith("--type=") for arg in args):
            browsers.append(entry)
        if entry["ParentProcessId"] == pid and "--type=renderer" in args:
            renderers.append(entry)
    if len(browsers) != 1:
        raise RuntimeError("Unable to identify this fixture's browser safely")
    return browsers[0], renderers


def _exit_fixture_process(entry):
    # Recheck image and creation time on the same handle used for termination.
    # CIM reports microseconds, so allow its rounding of the FILETIME by one µs.
    with windows_process._process(entry["ProcessId"], windows_process.QUERY | 1) as handle:
        if not handle:
            raise C.WinError(C.get_last_error())
        api = windows_process._api()
        image = C.create_unicode_buffer(32768)
        size = windows_process.DWORD(len(image))
        if not api.QueryFullProcessImageNameW(handle, 0, image, C.byref(size)):
            raise C.WinError(C.get_last_error())
        executable = Path(image.value)
        if (executable.name.lower() != "msedgewebview2.exe"
                or executable.resolve() != Path(entry["ExecutablePath"]).resolve()
                or abs(int(windows_process._created(handle)) - int(entry["Started"])) > 10):
            raise RuntimeError("The fixture process identity changed before termination")
        if not api.TerminateProcess(handle, 1):
            raise C.WinError(C.get_last_error())


def verify_crash_recovery(app, root, observed, captured, url):
    overview = "!!document.getElementById('ovHero')?.textContent.trim()"
    wait_for(lambda: script(app, overview), "The reopened dashboard has no fixture data")
    original = script(app, "performance.timeOrigin")
    browser, renderers = _fixture_processes(app.dashboard, root)
    if len(renderers) != 1:
        raise RuntimeError("Expected one renderer in the isolated, single-page fixture")
    window = app.dashboard.window
    _exit_fixture_process(renderers[0])

    def recovered():
        if 1 not in observed or app.dashboard.window != window:
            return False
        try:
            return script(app, f"location.origin === {json.dumps(url)} && "
                               f"performance.timeOrigin > {original} && {overview}", timeout=2)
        except (OSError, AssertionError):
            return False

    wait_for(recovered, "The fixture renderer exited but the dashboard did not reload")
    assert not captured, "A renderer exit sent the fixture to the browser"
    print("PASS renderer exit reloaded mock data in the same dashboard window")

    current_browser, _ = _fixture_processes(app.dashboard, root)
    if current_browser["ProcessId"] != browser["ProcessId"]:
        raise RuntimeError("The fixture browser PID changed after renderer recovery")
    _exit_fixture_process(current_browser)
    wait_for(lambda: 0 in observed and not app.dashboard.window and captured == [url],
             "The fixture browser exited without closing the window and calling fallback")
    assert app.window, "The tray window closed along with the dashboard"
    print("PASS browser exit closed the dashboard and called the stubbed fallback once")


def synthetic_screen():
    """Cover the monitor with a fixture so the capture contains no desktop data."""
    get_metrics = w.api(w.U, "GetSystemMetrics", C.c_int, C.c_int)
    width, height = get_metrics(0), get_metrics(1)
    colors = (0x5A39CE, 0x157DBA, 0x2082F3, 0x85951C, 0xAE4818, 0xD93C76)
    brushes = [w.solid_brush(color) for color in colors]

    @w.WNDPROC
    def draw(window, message, wp, lp):
        if message == 0xf:  # WM_PAINT
            ps = w.PAINTSTRUCT()
            dc = w.begin_paint(window, C.byref(ps))
            for index, brush in enumerate(brushes):
                row, col = divmod(index, 3)
                rect = W.RECT(col * width // 3, row * height // 2,
                              (col + 1) * width // 3, (row + 1) * height // 2)
                w.fill_rect(dc, C.byref(rect), brush)
            w.end_paint(window, C.byref(ps))
            return 0
        return w.default_proc(window, message, wp, lp)

    instance = w.get_module(None)
    window_class = w.WNDCLASS(0, draw, 0, 0, instance, None, None, None, None, "ATGlassFixture")
    assert w.register_class(C.byref(window_class))
    window = w.create_window(8, window_class.name, "Windows glass fixture", 0x80000000,
                             0, 0, width, height, None, None, instance, None)
    assert window
    w.show_window(window, 4)
    return window, width, height, get_metrics(80), draw, brushes


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--screenshots", type=Path, required=True)
    options = cli.parse_args()
    options.screenshots.mkdir(parents=True, exist_ok=True)
    w.enable_dpi_awareness()
    webview2.check(w.api(w.O, "CoInitializeEx", C.c_long, C.c_void_p, W.DWORD)(None, 2),
                   "CoInitializeEx")

    # Use the existing read-only synthetic preview, with an ephemeral port.
    address = []
    servers = []
    server_type = preview.D.Server

    def make_server(_, handler):
        server = server_type(("127.0.0.1", 0), handler)
        servers.append(server)
        address.append(f"http://127.0.0.1:{server.server_port}")
        return server

    with fixture_directory() as root, \
            patch.object(sys, "argv", ["preview_subagents.py"]), \
            patch.object(preview.D, "Server", make_server):
        thread = threading.Thread(target=preview.main, daemon=True)
        thread.start()
        wait_for(lambda: address, "Mock dashboard did not start")
        app = Tray(self_test=True)
        app.dashboard.data_dir = Path(root).resolve() / "dashboard-webview"
        app.monitor.url = address[0]
        backdrop, width, height, displays, draw, brushes = synthetic_screen()
        try:
            captured, observed = [], []
            recover_process = app.dashboard._process_failed

            def on_process_failed(kind):
                observed.append(kind)
                recover_process(kind)

            app.dashboard._process_failed = on_process_failed
            app.dashboard.fallback = captured.append
            app.monitor.request(True)
            app.monitor.start = app.monitor._active
            threading.Thread(target=app.worker, daemon=True).start()
            app.command(1)
            wait_for(lambda: app.dashboard.ready or captured, "Native dashboard launch timed out")
            assert not captured, "Native dashboard unexpectedly used the browser"
            window = app.dashboard.window
            max_width, max_height = min(width - 72, 1230), min(height - 72, 800)
            assert max_width >= 760 and max_height >= 560, "Fixture desktop is too small"

            def place(sx, sy):
                assert w.set_position(window, -1, (width - sx) // 2, (height - sy) // 2, sx, sy, 0)
                w.foreground(window)
                pump()

            def shot(name):
                for _ in range(6):
                    pump()
                screenshot(window, options.screenshots / (name + ".png"), composed=True)

            place(max_width, max_height)
            wait_for(lambda: script(app, "!!document.getElementById('ovHero').textContent.trim()"),
                     "Overview did not load")
            assert script(app, "document.documentElement.classList.contains('native-glass')")
            def capture_themes(scale):
                for theme in ("light", "dark"):
                    script(app, f"applyTheme('{theme}')")
                    wait_for(lambda: app.dashboard.mode == theme and script(app,
                             f"document.documentElement.dataset.resolved === '{theme}'"),
                             f"{theme} did not reach the page and native frame")
                    shot(f"{theme}-overview-{scale}")

            capture_themes(100)
            controller = app.dashboard.webview.controller
            base_scale = script(app, "devicePixelRatio")
            webview2._hr(controller, 8, "put_ZoomFactor", (C.c_double,), 1.25)
            wait_for(lambda: abs(script(app, "devicePixelRatio") - base_scale * 1.25) < 0.02,
                     "The fixture did not scale to 125% of its original size")
            capture_themes(125)
            webview2._hr(controller, 8, "put_ZoomFactor", (C.c_double,), 1.0)
            app.command(14)
            wait_for(lambda: script(app, "location.hash === '#sessions' && !!document.querySelector('[data-sess]')"),
                     "The second tray request did not navigate the original window to Sessions")
            assert app.dashboard.window == window
            script(app, "applyTheme('light'); scrollTo(0, 150)")
            wait_for(lambda: script(app, "scrollY > 0"), "The Sessions fixture could not scroll")
            shot("light-sessions-scrolled")
            script(app, "document.getElementById('filtersBtn').click()")
            wait_for(lambda: script(app, "document.getElementById('ddFilters').classList.contains('open')"),
                     "The filters menu did not open")
            before = script(app, "innerWidth")
            place(max(760, max_width - 230), max(560, max_height - 130))
            wait_for(lambda: script(app, "innerWidth") < before, "WebView2 did not resize with its parent")
            external = []
            app.dashboard.external = external.append
            script(app, "window.open('https://example.invalid/popout')")
            script(app, "location.href = 'https://example.invalid/link'")
            wait_for(lambda: external == ["https://example.invalid/popout", "https://example.invalid/link"],
                     "WebView2 did not hand off an external navigation")
            assert script(app, "location.hash") == "#sessions"
            w.send(window, 0x10, 0, 0)
            assert not app.dashboard.window and app.window
            app.command(1)
            wait_for(lambda: app.dashboard.ready, "The tray did not reopen the dashboard")
            verify_crash_recovery(app, Path(root).resolve(), observed, captured, address[0])
            captured.clear()
            app.dashboard.find_runtime = lambda: None
            with patch("windows.tray.webbrowser.open", side_effect=captured.append):
                app.command(1)
                wait_for(lambda: captured == [address[0]], "Missing WebView2 did not use the browser")
            print("PASS tray launch, theme bridge, window reuse, scroll, filters, resize, external links, close/reopen, browser fallback")
            print("Displays:", displays, "Windows app theme:", "light" if glass._read_setting("AppsUseLightTheme", 1) else "dark")
        finally:
            w.destroy_window(app.window)
            w.destroy_window(backdrop)
            for brush in brushes:
                w.delete_object(brush)
            servers[0].shutdown()
            thread.join()
            w.api(w.O, "CoUninitialize", None)()


if __name__ == "__main__":
    main()
