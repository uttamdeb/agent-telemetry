"""Actual Windows controls/rendering fixtures; stdlib only, no live telemetry.

Run on Windows: python tests/run_windows_native.py --screenshots windows-ui-fixtures
The images contain invented figures, not the user's dashboard or desktop.
"""
import argparse
import ctypes as C
import datetime
from pathlib import Path
import struct
import sys
import tempfile
import time
import zlib
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if sys.platform != "win32":
    raise SystemExit("Run these native rendering checks on Windows.")

import native
from windows import win32 as w
from windows.popover import palette
from windows.tray import Tray

W = w.W


class FixtureTray(Tray):
    def __init__(self):
        self.calls = []
        self.fixture_login = False
        super().__init__(self_test=True)

    def submit(self, operation, argument=None):
        self.calls.append((operation, argument))
        if operation in ("start", "stop", "quit"):
            self.monitor.request(operation == "start")

    def login_enabled(self):
        return self.fixture_login

    def toggle_login(self):
        self.fixture_login = not self.fixture_login

    def save_settings(self):
        pass  # Fixtures never write into real native preferences.


class BITMAPINFO(C.Structure):
    _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG),
        ("planes", W.WORD), ("bits", W.WORD), ("compression", W.DWORD),
        ("image_size", W.DWORD), ("x", W.LONG), ("y", W.LONG),
        ("used", W.DWORD), ("important", W.DWORD), ("colors", W.DWORD * 3)]


def screenshot(window, destination, background=None, *, composed=False):
    rect = W.RECT()
    assert w.api(w.U, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))(window, C.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    dc = w.get_dc(None)
    memory = w.compatible_dc(dc)
    image = w.bitmap(dc, width, height)
    old = w.select_object(memory, image)
    try:
        # Mock work areas can extend beyond the hosted desktop. PrintWindow's
        # compositor capture intermittently clips those off-screen regions to
        # black. WM_PRINT renders the actual HWND and its native children into
        # this DC synchronously, without depending on desktop visibility.
        if composed:
            # DWM and the WebView2 surface exist only in the composed screen image.
            bit_blt = w.api(w.G, "BitBlt", W.BOOL, W.HDC, C.c_int, C.c_int, C.c_int, C.c_int,
                            W.HDC, C.c_int, C.c_int, W.DWORD)
            assert bit_blt(memory, 0, 0, width, height, dc, rect.left, rect.top, 0x40cc0020)
        else:
            w.send(window, 0x317, memory, 0x1e)  # WM_PRINT: nonclient/client/background/children.
        w.select_object(memory, old)
        info = BITMAPINFO()
        info.size, info.width, info.height, info.planes, info.bits = 40, width, -height, 1, 32
        raw = C.create_string_buffer(width * height * 4)
        assert w.api(w.G, "GetDIBits", C.c_int, W.HDC, W.HBITMAP, W.UINT, W.UINT,
                     C.c_void_p, C.POINTER(BITMAPINFO), W.UINT)(dc, image, 0, height, raw, C.byref(info), 0) == height
        data = raw.raw
        # A blank window/failed owner draw must not pass as a screenshot test.
        assert len({data[i:i+3] for i in range(0, len(data), 4)}) > 100
        rows = bytearray()
        for y in range(height):
            rows.append(0)
            for x in range(width):
                i = (y * width + x) * 4
                rows.extend((data[i + 2], data[i + 1], data[i]))
        def chunk(kind, contents):
            return struct.pack(">I", len(contents)) + kind + contents + struct.pack(">I", zlib.crc32(kind + contents) & 0xffffffff)
        destination.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))
        if background is not None:
            i = ((height - 5) * width + width // 2) * 4
            actual = data[i + 2] | data[i + 1] << 8 | data[i] << 16
            assert actual == background, ("Footer area was not painted", actual, background, str(destination), width, height)
    finally:
        w.select_object(memory, old)
        w.delete_object(image)
        w.delete_dc(memory)
        w.release_dc(None, dc)


def pump():
    """Let Windows finish queued layout/paint work before capturing its output."""
    peek = w.api(w.U, "PeekMessageW", W.BOOL, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
    deadline = time.monotonic() + .05
    msg = W.MSG()
    while time.monotonic() < deadline:
        while peek(C.byref(msg), None, 0, 0, 1):
            w.translate(C.byref(msg))
            w.dispatch(C.byref(msg))
        time.sleep(.005)


def icon_fixture(icon, background, scale, destination=None):
    """Render the actual loaded notification icon via DrawIconEx, off desktop."""
    width, height = int(96 * scale), int(48 * scale)
    dc = w.get_dc(None)
    memory = w.compatible_dc(dc)
    image = w.bitmap(dc, width, height)
    old = w.select_object(memory, image)
    brush = w.solid_brush(background)
    try:
        rect = W.RECT(0, 0, width, height)
        assert w.fill_rect(memory, C.byref(rect), brush)
        for x, size in ((8, 16), (36, 20), (64, 24)):
            assert w.draw_icon(memory, int(x * scale), int((48 - size) / 2 * scale), icon,
                               int(size * scale), int(size * scale), 0, None, 3)
        w.select_object(memory, old)
        info = BITMAPINFO()
        info.size, info.width, info.height, info.planes, info.bits = 40, width, -height, 1, 32
        raw = C.create_string_buffer(width * height * 4)
        assert w.api(w.G, "GetDIBits", C.c_int, W.HDC, W.HBITMAP, W.UINT, W.UINT,
                     C.c_void_p, C.POINTER(BITMAPINFO), W.UINT)(dc, image, 0, height, raw, C.byref(info), 0) == height
        pixels = raw.raw
        assert len({pixels[i:i+3] for i in range(0, len(pixels), 4)}) > 100
        if destination:
            rows = bytearray()
            for y in range(height):
                rows.append(0)
                for x in range(width):
                    i = (y * width + x) * 4
                    rows.extend((pixels[i + 2], pixels[i + 1], pixels[i]))
            def chunk(kind, data):
                return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
            destination.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))
        # The unused GDI alpha byte is unspecified for a device-dependent bitmap.
        return b"".join(pixels[i:i+3] for i in range(0, len(pixels), 4))
    finally:
        w.select_object(memory, old)
        w.delete_object(brush)
        w.delete_object(image)
        w.delete_dc(memory)
        w.release_dc(None, dc)


def click(panel, identifier):
    handle = panel.controls.get(identifier) or panel.detail_ids.get(identifier)
    w.send(handle, 0xf5, 0, 0)  # BM_CLICK, actual native button routing.
    assert panel.error is None, panel.error


def detail_fixture(app, session_count=3, server_count=3, stale=False, retry=False):
    """Install invented details; never inspect the user's backend or ledger."""
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    sessions = []
    tools = (("claude", "Claude Code", "Anthropic"),
             ("codex", "Codex", "OpenAI"),
             ("copilot", "Copilot", "GitHub"))
    for index in range(session_count):
        source, tool, provider = tools[index % len(tools)]
        stamp = (now - datetime.timedelta(minutes=index)).isoformat().replace("+00:00", "Z")
        sessions.append({"key": "%064x" % (index + 1), "source": source, "tool": tool,
            "provider": provider if index != 1 else None,
            "title": ("A deliberately long invented session title that should stay fully accessible "
                      "while the visible row ends with an ellipsis %d" % index),
            "tokens": 145678 + index * 1000, "last_activity_at": stamp,
            "subagent": index == 2})
    app.monitor.activity = {"observed_at": now.isoformat().replace("+00:00", "Z"),
                            "window_seconds": 900, "sessions": sessions,
                            "total": session_count}
    app.monitor.activity_supported = True
    app.monitor.activity_stale = stale
    app.monitor.activity_error = "Could not refresh; retrying…" if retry else None
    app.monitor.servers = {"supported": True, "message": "", "servers": [
        {"state": "running" if index != 1 else "stopped",
         "title": ("An invented pinned project server with a long display name %d" % index),
         "host": "localhost", "port": 8000 + index,
         "isPinned": index in (0, 1)}
        for index in range(server_count)]}
    app.monitor.servers_supported = True
    app.monitor.servers_stale = stale
    app.monitor.servers_error = "Could not refresh; retrying…" if retry else None
    app.monitor.details_retry = retry


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--screenshots", type=Path, default=Path("windows-ui-fixtures"))
    options = args.parse_args()
    options.screenshots.mkdir(parents=True, exist_ok=True)
    w.enable_dpi_awareness()
    with tempfile.TemporaryDirectory() as temp, patch.object(native, "support_dir", return_value=Path(temp) / "control"):
        app = FixtureTray()
        panel = app.popover
        try:
            expected_icon = w.load_image(None, str(ROOT / "windows/assets/AgentTelemetry.ico"), 1, 32, 32, 0x10)
            assert expected_icon
            try:
                for dark in (False, True):
                    background = palette(dark)["bg"]
                    for scale in (1, 1.5, 2):
                        pixels = icon_fixture(app.base_icon, background, scale, options.screenshots / (
                            "tray-icon-%s-%s.png" % ("dark" if dark else "light", int(scale * 100))))
                        assert pixels == icon_fixture(expected_icon, background, scale), "Tray icon differs from the app mark"
            finally:
                w.destroy_icon(expected_icon)
            print("PASS actual tray icon matches the application mark in both themes at 100/150/200%")
            app.monitor.request(True)
            app.monitor.summary = {"date": datetime.date.today().isoformat(), "tokens": 15094633, "spend": 2.59}
            app.monitor._state("Monitoring on", False)
            detail_fixture(app)
            panel.show()
            assert w.is_visible(panel.window)
            assert not w.is_visible(panel.combo), "Settings should start collapsed"
            click(panel, 9)
            assert panel.expanded and w.is_visible(panel.combo)
            click(panel, 9)
            assert not panel.expanded and not w.is_visible(panel.combo)
            click(panel, 2)
            assert app.calls[-1] == ("stop", None)
            click(panel, 2)
            assert app.calls[-1] == ("start", None)
            panel.update(force=True)
            click(panel, 3)
            assert app.calls[-1] == ("refresh", None)
            click(panel, 9)
            click(panel, 11)
            assert app.settings["display"] == "numbers"
            click(panel, 10)
            assert app.settings["display"] == "icon" and app.nid.icon == app.base_icon
            click(panel, 5)
            assert app.settings["auto_start"] is True
            click(panel, 6)
            assert app.fixture_login is True
            w.send(panel.combo, 0x14e, 4, 0)
            w.send(panel.panel, 0x111, 20 | 1 << 16, panel.combo)
            assert app.calls[-1] == ("interval", 0)
            app.monitor.interval = 0
            panel.update(force=True)
            assert w.send(panel.combo, 0x147, 0, 0) == 4
            # Repeated summary changes retain actual focus/handles, not rebuilt UI.
            handles = dict(panel.controls)
            w.set_focus(panel.controls[9])
            app.monitor.summary["tokens"] += 1
            panel.update()
            assert panel.controls == handles and w.get_focus() == handles[9]
            # Clock/data refreshes must not dismiss an open dropdown or steal focus.
            w.set_focus(panel.combo)
            w.send(panel.combo, 0x14f, 1, 0)  # CB_SHOWDROPDOWN
            pump()
            assert w.send(panel.combo, 0x157, 0, 0), "Dropdown did not open"
            app.monitor.summary["tokens"] += 1
            panel.update()
            pump()
            assert w.is_visible(panel.window) and w.send(panel.combo, 0x157, 0, 0), "Refresh dismissed the dropdown"
            w.send(panel.combo, 0x14f, 0, 0)
            # Both themes and realistic DPI scales, collapsed and expanded.
            panel.work = (0, 0, 2400, 1600)
            panel.anchor = (2000, 1540, 2032, 1572)
            for dark in (False, True):
                panel.dark = dark
                panel.colors = palette(dark)
                w.delete_object(panel.brush)
                panel.brush = w.solid_brush(panel.colors["bg"])
                for scale in (1, 1.5, 2):
                    panel.scale = scale
                    panel._fonts()
                    for expanded in (False, True):
                        panel.expanded = expanded
                        panel.update(force=True)
                        panel.reposition()
                        w.update_window(panel.window)
                        pump()
                        assert panel.expanded == expanded, ("Layout changed during paint", expanded, panel.expanded)
                        assert panel.error is None, panel.error
                        assert w.is_visible(panel.panel), "Recent-session and server lists must remain visible"
                        assert w.is_visible(panel.detail_controls["session"][0]), "Recent sessions must show by default"
                        rows = panel.detail_layout
                        assert rows["sessions"][-1]["top"] + rows["sessions"][-1]["height"] == rows["activity_link_y"]
                        assert rows["activity_link_y"] + 22 < rows["server_heading_y"]
                        assert rows["server_link_y"] + 22 <= panel.geometry["settings_content_height"]
                        assert rows["sessions"][0]["tool"] and "session tokens" in rows["sessions"][0]["subtitle"]
                        print("Capture", dark, scale, expanded, panel.geometry)
                        screenshot(panel.window, options.screenshots / ("%s-%s-%s.png" % (
                            "dark" if dark else "light", int(scale * 100), "expanded" if expanded else "collapsed")), panel.colors["bg"])
                        assert panel.expanded == expanded, "Printing toggled settings"
                # Also capture a typical short list so the card heights and navigation
                # can be compared with the Mac menu independently of truncation.
                detail_fixture(app, server_count=1)
                for row, title in zip(app.monitor.activity["sessions"], (
                        "Polish the settings drawer", "Review the tray layout", "Check keyboard shortcuts")):
                    row["title"] = title
                app.monitor.servers["servers"][0]["title"] = "Dashboard preview"
                panel.expanded = False
                panel.update(force=True)
                pump()
                screenshot(panel.window, options.screenshots / ("dark-menu.png" if dark else "light-menu.png"),
                           panel.colors["bg"])
                detail_fixture(app)
                panel.expanded = True
                panel.update(force=True)
            assert len(panel.detail_view["sessions"]) == 3
            assert len(panel.detail_view["servers"]) == 3
            assert "session tokens" in panel.detail_labels[200]
            assert "fully accessible" in panel.detail_labels[200]
            assert "last active" in panel.detail_labels[200]
            click(panel, 200)
            assert app.calls[-1] == ("open", "sessions")
            assert not w.is_visible(panel.window)
            panel.dismissed_at = 0
            panel.show()
            # Manual mode ages rows out by timestamp without another request.
            app.monitor.interval = 0
            app.monitor.activity["sessions"] = [dict(row, last_activity_at=(
                datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=16)
            ).isoformat().replace("+00:00", "Z")) for row in app.monitor.activity["sessions"]]
            panel.update(force=True)
            assert not panel.detail_view["sessions"]
            assert "No local sessions active" in panel.detail_view["session_message"]
            detail_fixture(app)
            panel.update(force=True)
            # Empty, stale and retry states use invented data and make no requests.
            detail_fixture(app, 0, 0)
            panel.update(force=True)
            assert "No local sessions active" in panel.detail_view["session_message"]
            assert "No pinned or running" in panel.detail_view["server_message"]
            panel.dark = False
            panel.colors = palette(False)
            w.delete_object(panel.brush)
            panel.brush = w.solid_brush(panel.colors["bg"])
            panel.scale = 1
            panel._fonts()
            panel.update(force=True)
            screenshot(panel.window, options.screenshots / "light-100-empty-details.png")
            detail_fixture(app, 3, 3, stale=True, retry=True)
            panel.update(force=True)
            assert panel.detail_view["activity_stale"] and panel.detail_view["server_stale"]
            assert "Retrying" in panel.detail_view["activity_status"]
            screenshot(panel.window, options.screenshots / "light-100-stale-retry-details.png")
            # Failure retains the last figures and exposes Retry, not a blank card.
            app.monitor._state("Dashboard unavailable; showing the last successful refresh. Retrying…", True)
            panel.update(force=True)
            assert panel.warning and w.is_visible(panel.controls[12])
            screenshot(panel.window, options.screenshots / "light-200-stale.png")
            click(panel, 12)
            assert app.calls[-1] == ("start", None)
            # An actual clipped settings HWND on a small 200% work area; footer
            # remains visible and keyboard focus scrolls Import into view.
            panel.scale = 2
            panel._fonts()
            panel.work = (0, 0, 1600, 960)
            panel.anchor = (1500, 940, 1532, 960)
            app.monitor.request(False)  # Import can receive focus only when enabled.
            panel.update(force=True)
            assert panel.geometry["height"] <= 480
            assert panel.geometry["settings_height"] < panel.geometry["settings_content_height"]
            panel.scroll = 0
            panel.expanded = False
            panel.update(force=True)
            assert w.is_visible(panel.detail_controls["session"][0])
            screenshot(panel.window, options.screenshots / "light-200-small-screen-details.png",
                       panel.colors["bg"])
            panel.expanded = True
            panel.update(force=True)
            last_server = panel.detail_controls["server"][2]
            w.set_focus(last_server)
            pump()
            assert panel.scroll > 0, "Focusing the last server row should scroll it into view"
            last_server_row = panel.detail_rows[205]
            assert last_server_row["top"] >= panel.scroll
            assert last_server_row["top"] + last_server_row["height"] <= (
                panel.scroll + panel.geometry["settings_height"])
            w.set_focus(panel.controls[13])
            pump()
            link = panel.detail_layout["server_link_y"]
            assert panel.scroll <= link and link + 22 <= panel.scroll + panel.geometry["settings_height"]
            click(panel, 205)
            assert app.calls[-1] == ("open", "local-servers")
            assert not w.is_visible(panel.window)
            panel.dismissed_at = 0
            panel.show()
            panel.scale = 2
            panel._fonts()
            panel.work = (0, 0, 1600, 960)
            panel.anchor = (1500, 940, 1532, 960)
            panel.update(force=True)
            w.set_focus(panel.controls[7])
            top = panel.setting_tops(panel.geometry["settings_start"])[7]
            assert panel.scroll <= top and top + 28 <= panel.scroll + panel.geometry["settings_height"], (
                "Import focus did not scroll settings into view", panel.scroll, panel.expanded, panel.geometry)
            assert w.is_visible(panel.controls[8])
            pump()
            screenshot(panel.window, options.screenshots / "light-200-small-screen.png", panel.colors["bg"])
            app.monitor.request(False)
            app.monitor._state("Monitoring off", False)
            panel.update(force=True)
            app.choose_import = lambda: app.calls.append(("import-dialog", None))
            click(panel, 7)
            assert app.calls[-1] == ("import-dialog", None)
            assert not w.is_visible(panel.window)
            panel.dismissed_at = 0
            panel.show()
            click(panel, 1)
            assert app.calls[-1] == ("open", None) and not w.is_visible(panel.window)
            panel.dismissed_at = 0
            panel.show()
            click(panel, 13)
            assert app.calls[-1] == ("open", "local-servers") and not w.is_visible(panel.window)
            panel.dismissed_at = 0
            panel.show()
            click(panel, 14)
            assert app.calls[-1] == ("open", "sessions") and not w.is_visible(panel.window)
            panel.dismissed_at = 0
            panel.show()
            # Busy shutdown must leave Quit visible and prevent a duplicate Quit.
            panel.scale = 2
            panel._fonts()
            panel.work = (0, 0, 2400, 1600)
            panel.anchor = (2000, 1540, 2032, 1572)
            app.quitting = True
            panel.update(force=True)
            assert w.is_visible(panel.controls[8]) and not w.is_enabled(panel.controls[8])
            assert not w.is_enabled(panel.controls[2])
            screenshot(panel.window, options.screenshots / "light-200-saving.png")
            app.quitting = False
            panel.update(force=True)
            # Actual dialog keyboard routing closes the popup on Escape.
            previous_calls = list(app.calls)
            msg = W.MSG()
            msg.hWnd, msg.message, msg.wParam = panel.window, 0x100, 0x1b
            assert w.dialog_message(panel.window, C.byref(msg))
            assert not w.is_visible(panel.window)
            assert app.calls == previous_calls, "Escape must not request Stop or Quit"
            panel.dismissed_at = 0
            panel.show()
            w.send(panel.window, 6, 0, 0)
            assert not w.is_visible(panel.window), "Outside activation must dismiss"
            assert panel.error is None, panel.error
            print("PASS Windows native popover actions, focus, Escape/outside dismissal, scrolling, recent-session aging, local servers, stale/retry/saving states and mock-data render fixtures")
        finally:
            w.destroy_window(app.window)


if __name__ == "__main__":
    main()
