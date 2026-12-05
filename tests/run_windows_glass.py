"""Exercise the actual tray dashboard against invented data on Windows 11.

Run: python tests/run_windows_glass.py --screenshots <outside the checkout>
"""

import argparse
import ctypes as C
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_windows_native import W, pump, screenshot, w

import native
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


def wait_for(condition, description):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        pump()
        if condition():
            return
    raise AssertionError(description)


def script(app, source):
    result = []

    def complete(hr, value):
        result.append((hr, value))

    view = app.dashboard.webview
    view._with_callback(
        "49511172-cc67-4bca-9923-137112f4c4cc", (C.c_long, W.LPCWSTR), complete,
        lambda callback: webview2._hr(view.core, 29, "ExecuteScript",
                                     (W.LPCWSTR, C.c_void_p), source, callback))
    wait_for(lambda: result, "Dashboard script did not finish")
    hr, value = result[0]
    webview2.check(hr, "Run dashboard fixture script")
    return json.loads(value)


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
        app.dashboard.data_dir = Path(root) / "webview"
        app.monitor.url = address[0]
        backdrop, width, height, displays, draw, brushes = synthetic_screen()
        try:
            captured = []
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
            for theme in ("light", "dark"):
                script(app, f"applyTheme('{theme}')")
                wait_for(lambda: app.dashboard.mode == theme and script(app,
                         f"document.documentElement.dataset.resolved === '{theme}'"),
                         f"{theme} did not reach the page and native frame")
                shot(theme + "-overview")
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
            shot("light-filters")
            before = script(app, "innerWidth")
            place(max(760, max_width - 230), max(560, max_height - 130))
            wait_for(lambda: script(app, "innerWidth") < before, "WebView2 did not resize with its parent")
            shot("light-resized")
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
            app.dashboard.close()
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
