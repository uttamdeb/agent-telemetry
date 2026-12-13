"""Native Win32 counterpart of macOS StatusMenu, using only Python's stdlib.

Standard button/combobox HWNDs provide keyboard navigation and accessibility names;
owner drawing supplies the shared card layout instead of a long system context menu.
Network, parsing and shutdown work stays on Tray's existing serialized worker.
"""
from pathlib import Path
import time
import traceback

from windows import win32 as w
from windows.presentation import (WIDTH, PANEL_WIDTH, INTERVALS, compact, figures, layout,
                                  local_servers, position, recent_sessions)

C, W = w.C, w.W


def color(hexadecimal):
    red, green, blue = bytes.fromhex(hexadecimal)
    return red | green << 8 | blue << 16


def palette(dark=None):
    contrast = w.HIGHCONTRAST(C.sizeof(w.HIGHCONTRAST), 0, None)
    if w.system_parameters(0x42, contrast.size, C.byref(contrast), 0) and contrast.flags & 1:
        return {"bg": w.system_color(5), "card": w.system_color(5),
                "text": w.system_color(8), "muted": w.system_color(8),
                "line": w.system_color(8), "accent": w.system_color(13),
                "on_accent": w.system_color(14), "good": w.system_color(8),
                "warning": w.system_color(8), "hover": w.system_color(15), "link": w.system_color(26)}
    if dark is None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                dark = not winreg.QueryValueEx(key, "AppsUseLightTheme")[0]
        except OSError:
            dark = False
    values = ("131519", "1a1d22", "eceef2", "a7aeb8", "30353d", "eceef2", "131519", "3fb96f", "e0a83a", "2b3038") if dark else (
        "ffffff", "f3f4f6", "101318", "4f5763", "d3d7dd", "101318", "ffffff", "16803c", "8f5a00", "e8eaee")
    colors = dict(zip(("bg", "card", "text", "muted", "line", "accent", "on_accent", "good", "warning", "hover"), map(color, values)))
    colors["link"] = color("75baff" if dark else "0063b7")
    return colors


class Popover:
    # Optional rows supplied by a downstream client, in logical pixels.
    top_extra = 0
    form_extra = 0

    def __init__(self, tray):
        self.tray = tray
        self.window = None
        self.panel = None
        self.expanded = False
        self.scroll = 0
        self.scale = 1
        self.dark = None  # OS preference; explicit overrides used only by fixtures.
        self.colors = palette()
        self.header_icon = w.load_image(None, str(Path(__file__).parent / "assets" / "AgentTelemetry.ico"), 1, 64, 64, 0x10)
        if not self.header_icon:
            raise C.WinError(C.get_last_error())
        self.fonts = {}
        self.controls = {}
        self.labels = {}
        self.detail_controls = {"session": [], "server": []}
        self.detail_ids = {}
        self.detail_labels = {}
        self.detail_rows = {}
        self.snapshot = tray.monitor.snapshot()
        self.detail_view = None
        self.detail_layout = None
        self.busy = False
        self.warning = False
        self.error = None
        self.layout_key = None
        self.last_interval = None
        self.anchor = (0, 0, 0, 0)
        self.work = (0, 0, 1920, 1080)
        self.dismissed_at = 0
        self.callback = w.WNDPROC(self.window_proc)
        cls = w.WNDCLASS(0x20000, self.callback, 0, 0, tray.instance, tray.base_icon,
                         w.api(w.U, "LoadCursorW", W.HANDLE, W.HINSTANCE, C.c_void_p)(None, C.c_void_p(32512)),
                         None, None, "AgentTelemetryPopover")
        if not w.register_class(C.byref(cls)):
            raise C.WinError(C.get_last_error())
        self.window = w.create_window(0x10088, cls.name, "AgentTelemetry — Today", 0x82000000,
                                     0, 0, WIDTH, 250, tray.window, None, tray.instance, None)
        if not self.window:
            raise C.WinError(C.get_last_error())
        self.brush = w.solid_brush(self.colors["bg"])
        panel_class = w.WNDCLASS(0, self.callback, 0, 0, tray.instance, None,
                                 cls.cursor, None, None, "AgentTelemetrySettings")
        if not w.register_class(C.byref(panel_class)):
            raise C.WinError(C.get_last_error())
        self.panel = w.create_window(0x10000, panel_class.name, "Details and settings", 0x42000000,
                                     0, 0, 0, 0, self.window, None, tray.instance, None)
        if not self.panel:
            raise C.WinError(C.get_last_error())
        # Standard HWNDs retain focus, keyboard and accessibility behavior.
        for identifier, title in ((2, "Start monitoring"), (9, "Details & settings"),
            (1, "Open dashboard"), (13, "Manage all servers"), (3, "Refresh now"), (8, "Quit AgentTelemetry"),
            (14, "View sessions for the last 7 days"),
            (10, "Icon"), (11, "Numbers"), (6, "Open at login"),
            (5, "Start monitoring automatically"), (7, "Import existing data…"), (12, "Retry")):
            handle = w.create_window(0, "BUTTON", title, 0x5001400b, 0, 0, 0, 0,
                                      self.panel if identifier in (5, 6, 7, 10, 11, 13, 14) else self.window,
                                      identifier + 100, tray.instance, None)
            if not handle:
                raise C.WinError(C.get_last_error())
            self.controls[identifier] = handle
            self.labels[identifier] = title
        self.combo = w.create_window(0, "COMBOBOX", "Refresh interval", 0x50210313,
                                      0, 0, 200, 180, self.panel, 20, tray.instance, None)
        if not self.combo:
            raise C.WinError(C.get_last_error())
        for _, title in INTERVALS:
            w.send_text(self.combo, 0x143, 0, title)  # CB_ADDSTRING
        # Owner-drawn buttons keep complete accessible names and keyboard
        # focus while the parent paints compact list rows.
        for kind, identifiers in (("session", (200, 201, 202)), ("server", (203, 204, 205))):
            for identifier in identifiers:
                handle = w.create_window(0, "BUTTON", "", 0x5001400b, 0, 0, 0, 0,
                                         self.panel, identifier, tray.instance, None)
                if not handle:
                    raise C.WinError(C.get_last_error())
                self.detail_controls[kind].append(handle)
                self.detail_ids[identifier] = handle
                self.detail_labels[identifier] = ""
        w.set_position(self.panel, self.controls[9], 0, 0, 0, 0, 0x13)  # Dialog tab order: header, details, settings, footer.
        # Each navigation link follows its own list in the tab order.
        for link, last in ((14, 202), (13, 205)):
            w.set_position(self.controls[link], self.detail_ids[last], 0, 0, 0, 0, 0x13)
        w.set_position(self.combo, self.controls[11], 0, 0, 0, 0, 0x13)
        self._fonts()
        self.update(force=True)

    def p(self, logical):
        return round(logical * self.scale)

    def rect(self, x, y, width, height):
        return W.RECT(self.p(x), self.p(y), self.p(x + width), self.p(y + height))

    def _fonts(self):
        for font in self.fonts.values():
            w.delete_object(font)
        self.fonts = {}
        for size, weight in ((10, 400), (10, 600), (11, 400), (11, 600),
                             (12, 400), (12, 600), (13, 600), (15, 600), (17, 600), (20, 600)):
            font = w.create_font(-self.p(size), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 0, 5, "Segoe UI")
            if not font:
                raise C.WinError(C.get_last_error())
            self.fonts[size, weight] = font
        w.send(self.combo, 0x30, self.fonts[12, 400], 1)
        w.send(self.combo, 0x153, C.c_size_t(-1).value, self.p(24))  # CB_SETITEMHEIGHT selection
        w.send(self.combo, 0x153, 0, self.p(24))

    def _place(self, identifier, x, y, width, height, visible=True):
        handle = self.combo if identifier == 20 else self.controls[identifier]
        w.set_position(handle, None, self.p(x), self.p(y), self.p(width), self.p(height), 0x14)
        w.show_window(handle, 5 if visible else 0)

    def _label(self, identifier, text):
        if self.labels[identifier] != text:
            self.labels[identifier] = text
            w.set_text(self.controls[identifier], text)

    @staticmethod
    def _detail_projection(snapshot):
        sessions = recent_sessions(snapshot)
        servers = local_servers(snapshot)
        activity_supported = snapshot.get("activity_supported")
        server_supported = snapshot.get("servers_supported")
        activity_error = snapshot.get("activity_error")
        server_error = snapshot.get("servers_error")
        offline = not snapshot.get("requested")
        summary_stale = bool(snapshot.get("stale"))
        activity_stale = bool(snapshot.get("activity_stale") or offline or summary_stale)
        server_stale = bool(snapshot.get("servers_stale") or offline or summary_stale)
        if activity_supported is False:
            session_message = "Update dashboard to see recent sessions."
        elif activity_error:
            session_message = "Recent sessions unavailable; retrying…"
        elif not sessions:
            session_message = ("Start monitoring to load recent sessions."
                               if activity_supported is None and offline else
                               "Loading recent sessions…" if activity_supported is None else
                               "No local sessions active in the last 15 minutes.")
        else:
            session_message = ""
        server_value = snapshot.get("servers") or {}
        if server_supported is False:
            message = server_value.get("message") if isinstance(server_value, dict) else ""
            server_message = message or "Update dashboard to see local servers."
        elif server_error:
            server_message = "Local servers unavailable; retrying…"
        elif not servers:
            server_message = ("Start monitoring to load local servers."
                              if server_supported is None and offline else
                              "Loading local servers…" if server_supported is None else
                              "No pinned or running local servers.")
        else:
            server_message = ""
        activity_status = ("Monitoring off · may be stale" if offline else
                           "Retrying; showing last check" if activity_error else
                           "Showing last check; may be stale" if activity_stale else
                           "Loading recent activity…" if activity_supported is None else "")
        server_status = ("Monitoring off · may be stale" if offline else
                         "Retrying; showing last check" if server_error else
                         "Showing last check; may be stale" if server_stale else
                         "Loading server details…" if server_supported is None else "")
        return {"sessions": sessions, "servers": servers,
                "session_message": session_message, "server_message": server_message,
                "activity_status": activity_status, "server_status": server_status,
                "activity_stale": activity_stale, "server_stale": server_stale}

    @staticmethod
    def _detail_layout(view, start=0):
        session_rows = []
        for row in view.get("sessions", []):
            provider = row.get("provider")
            tokens = row.get("tokens")
            token_label = (compact(tokens) + " session tokens") if tokens is not None else "session tokens unavailable"
            tool = row.get("tool", "Tool")
            if provider and provider.casefold() != tool.casefold():
                tool += "  " + provider
            if row.get("subagent"):
                tool += "  ·  Subagent"
            accessible_parts = [row.get("tool", "Tool")]
            if provider:
                accessible_parts.append(provider)
            accessible_parts.extend((row.get("title", "Untitled session"), token_label,
                                     "last active " + row.get("age", "recently")))
            if row.get("subagent"):
                accessible_parts.append("subagent")
            session_rows.append({"title": row.get("title", "Untitled session"),
                "tool": tool, "subagent": row.get("subagent"),
                "subtitle": row.get("age", "Recently") + "  ·  " + token_label,
                "accessible": "; ".join(accessible_parts), "height": 50})
        if not session_rows and view.get("session_message"):
            session_rows.append({"title": view["session_message"], "subtitle": "", "tone": "muted",
                                 "accessible": view["session_message"], "height": 34})

        server_rows = []
        for row in view.get("servers", []):
            state = "Running" if row.get("state") == "running" else "Stopped"
            state_label = ("Pinned · " if row.get("isPinned") else "") + state
            title, address = row.get("title", "Local server"), row.get("address", "")
            server_rows.append({"title": title, "subtitle": state_label + " · " + address,
                "running": state == "Running",
                "accessible": "; ".join((state_label, title, address)), "height": 36})
        if not server_rows and view.get("server_message"):
            server_rows.append({"title": view["server_message"], "subtitle": "", "tone": "muted",
                                "accessible": view["server_message"], "height": 34})

        # One card per section, including its own keyboard-accessible dashboard link.
        # At most three rows of each kind and two stale notices fit the 420px budget.
        positions = {}
        y = start
        for kind, rows, heading in (("activity", session_rows, 39), ("server", server_rows, 27)):
            positions[kind + "_heading_y"] = y
            y += heading
            positions[kind + "_status_y"] = y
            if view.get(kind + "_status"):
                y += 17
            for row in rows:
                row["top"] = y
                y += row["height"]
            positions[kind + "_link_y"] = y
            y += 26
            if kind == "activity":
                y += 10
        return dict(positions, sessions=session_rows, servers=server_rows, content_height=y - start)

    def _set_detail_controls(self, rows, controls, first_id):
        for index, handle in enumerate(controls):
            identifier = first_id + index
            if index < len(rows):
                row = rows[index]
                self.detail_rows[identifier] = row
                label = row["accessible"]
                if self.detail_labels[identifier] != label:
                    self.detail_labels[identifier] = label
                    w.set_text(handle, label)
                self._place_detail(handle, row["top"] - self.scroll,
                                   row.get("height", 34), True)
            else:
                self.detail_rows.pop(identifier, None)
                self._place_detail(handle, 0, 0, False)
            w.invalidate(handle, None, False)

    def place_details(self):
        """Lay out readable list rows inside the existing scrolling HWND."""
        rows = self.detail_layout or {"sessions": [], "servers": []}
        self._set_detail_controls(rows["sessions"], self.detail_controls["session"], 200)
        self._set_detail_controls(rows["servers"], self.detail_controls["server"], 203)

    def _place_detail(self, handle, y, height, visible):
        width = getattr(self, "settings_width", PANEL_WIDTH)
        w.set_position(handle, None, self.p(6), self.p(y), self.p(width - 12), self.p(height), 0x14)
        w.show_window(handle, 5 if visible else 0)

    def update(self, force=False):
        snapshot = self.tray.monitor.snapshot()
        detail_view = self._detail_projection(snapshot)
        details_changed = detail_view != self.detail_view
        busy = bool(self.tray.queue.unfinished_tasks)
        # Routine clock polling should not disable buttons/focus every second.
        busy = busy and self.tray.pending_ui > 0
        changed = force or snapshot != self.snapshot or details_changed or busy != self.busy or self.last_interval != self.tray.monitor.interval
        self.snapshot, self.detail_view, self.busy = snapshot, detail_view, busy
        self.last_interval = self.tray.monitor.interval
        if not changed:
            return
        status = snapshot["status"]
        self.warning = snapshot["stale"] or not (status in ("Monitoring on", "Monitoring off", "Using existing dashboard")
            or status.startswith(("Starting", "Stopping", "History imported")))
        max_height = int((self.work[3] - self.work[1]) / self.scale)
        detail_layout = self._detail_layout(detail_view)
        key = (self.expanded, snapshot["stale"], self.warning, self.scale, max_height,
               detail_layout["content_height"], self.top_extra, self.form_extra)
        geometry_changed = key != self.layout_key
        self.layout_key = key
        self.geometry = layout(self.expanded, snapshot["stale"], self.warning, max_height,
                               list_height=detail_layout["content_height"],
                               top_extra=self.top_extra, form_extra=self.form_extra)
        self.detail_layout = self._detail_layout(detail_view, self.geometry["list_start"]) if self.expanded else detail_layout
        details, settings, dashboard, footer = (self.geometry[k] for k in ("details", "settings", "dashboard", "footer"))
        if geometry_changed:
            self._place(2, WIDTH - 59, 16, 50, 28)
            self._place(9, 14, details, PANEL_WIDTH, 32)
            self._place(12, WIDTH - 74, details - 29, 60, 24, self.warning)
            self.place_settings()
            self._place(1, 14, dashboard, PANEL_WIDTH, 32)
            self._place(3, 14, footer, 108, 26)
            self._place(8, 124, footer, PANEL_WIDTH - 110, 26)
        elif details_changed:
            # Status lines may swap sections without changing the total height.
            self.place_settings()
        requested = snapshot["requested"]
        closing = self.tray.quitting
        w.enable_window(self.controls[2], not closing and not busy)
        w.enable_window(self.controls[3], requested and not busy and not closing)
        w.enable_window(self.combo, requested and not busy and not closing)
        w.enable_window(self.controls[7], not requested and not self.tray.monitor.process and not busy and not closing)
        w.enable_window(self.controls[1], not busy and not closing)
        w.enable_window(self.controls[13], not busy and not closing)
        w.enable_window(self.controls[14], not busy and not closing)
        w.enable_window(self.controls[12], not busy and not closing)
        w.enable_window(self.controls[8], not closing)
        for identifier in (5, 6, 10, 11):
            w.enable_window(self.controls[identifier], not closing)
        self._label(2, ("Stop" if requested else "Start") + " monitoring")
        self._label(9, "Settings — " + ("expanded" if self.expanded else "collapsed"))
        self._label(5, "Start monitoring automatically — " + ("on" if self.tray.settings.get("auto_start") else "off"))
        self._label(6, "Open at login — " + ("on" if self.tray.login_enabled() else "off"))
        self._label(10, "Icon" + (" — selected" if self.tray.settings.get("display", "icon") == "icon" else ""))
        self._label(11, "Numbers" + (" — selected" if self.tray.settings.get("display") == "numbers" else ""))
        self._label(8, "Saving usage history…" if closing else "Quit AgentTelemetry")
        # Do not change a combo selection underneath an open dropdown.
        if not w.send(self.combo, 0x157, 0, 0):
            selection = next((i for i, row in enumerate(INTERVALS) if row[0] == self.tray.monitor.interval), 0)
            w.send(self.combo, 0x14e, selection, 0)
        tokens, spend = figures(snapshot)
        w.set_text(self.window, "AgentTelemetry — Today: %s tokens, estimated spend %s — %s" % (tokens, spend, status))
        if geometry_changed and w.is_visible(self.window):
            self.reposition()
        w.invalidate(self.window, None, False)
        for handle in self.controls.values():
            w.invalidate(handle, None, False)
        w.invalidate(self.panel, None, False)

    def setting_tops(self, setting_start):
        """Share control positions with keyboard scrolling and extended settings."""
        return {10: setting_start + 6, 11: setting_start + 6, 20: setting_start + 43,
                6: setting_start + 79, 5: setting_start + 108,
                7: setting_start + 138 + self.form_extra,
                14: self.detail_layout["activity_link_y"], 13: self.detail_layout["server_link_y"]}

    def place_settings(self):
        g = self.geometry
        height = g["settings_height"]
        content_height = g["settings_content_height"]
        self.scroll = min(self.scroll, max(0, content_height - height))
        scrolling = height < content_height
        w.set_position(self.panel, None, self.p(14), self.p(g["settings"]), self.p(PANEL_WIDTH), self.p(height), 0x14)
        w.show_scrollbar(self.panel, 1, scrolling)
        w.show_window(self.panel, 5)
        width = self.settings_width = PANEL_WIDTH - (22 if scrolling else 0)
        picker = width - 126 - 8
        half = (picker - 4) // 2
        tops = self.setting_tops(g["settings_start"] or 0)
        for identifier, x, size, h in ((10, 126, half, 28), (11, 130 + half, picker - half - 4, 28),
                                       (20, 126, picker, 170), (6, 8, width - 16, 26),
                                       (5, 8, width - 16, 26), (7, 8, width - 16, 28)):
            self._place(identifier, x, tops[identifier] - self.scroll, size, h, self.expanded)
        for link in (14, 13):
            self._place(link, 8, tops[link] - self.scroll, width - 16, 22)
        self.place_details()
        info = w.SCROLLINFO(C.sizeof(w.SCROLLINFO), 7, 0, content_height - 1, height, self.scroll, 0)
        w.set_scroll(self.panel, 1, C.byref(info), True)
        w.invalidate(self.panel, None, False)

    def reposition(self):
        x, y = position(self.anchor, self.work, (self.p(WIDTH), self.p(self.geometry["height"])), self.p(8))
        w.set_position(self.window, W.HWND(-1), x, y, self.p(WIDTH), self.p(self.geometry["height"]), 0x10)
        region = w.round_region(0, 0, self.p(WIDTH) + 1, self.p(self.geometry["height"]) + 1, self.p(18), self.p(18))
        if region and not w.set_region(self.window, region, True):
            w.delete_object(region)
        # SetWindowRgn owns a successfully installed region; do not delete it.

    def show(self):
        if w.is_visible(self.window):
            self.hide()
            return
        # Clicking the tray icon first deactivates the popup, then delivers its click.
        if time.monotonic() - self.dismissed_at < .25:
            return
        rect = W.RECT()
        identity = w.NOTIFYICONIDENTIFIER(C.sizeof(w.NOTIFYICONIDENTIFIER), self.tray.window, 1, w.GUID())
        if w.icon_rect(C.byref(identity), C.byref(rect)) != 0:
            cursor = W.POINT()
            w.get_cursor(C.byref(cursor))
            rect = W.RECT(cursor.x, cursor.y, cursor.x, cursor.y)
        monitor = w.monitor_from_rect(C.byref(rect), 2)
        info = w.MONITORINFO()
        info.size = C.sizeof(info)
        if not w.monitor_info(monitor, C.byref(info)):
            raise C.WinError(C.get_last_error())
        self.anchor = (rect.left, rect.top, rect.right, rect.bottom)
        self.work = (info.work.left, info.work.top, info.work.right, info.work.bottom)
        self.scale = w.dpi_for_monitor(monitor) / 96
        # Each navigation link follows its own list in the tab order.
        for link, last in ((14, 202), (13, 205)):
            w.set_position(self.controls[link], self.detail_ids[last], 0, 0, 0, 0, 0x13)
        w.set_position(self.combo, self.controls[11], 0, 0, 0, 0, 0x13)
        self._fonts()
        self.update(force=True)
        self.reposition()
        w.show_window(self.window, 5)
        w.foreground(self.window)
        w.set_focus(self.controls[2])
        w.update_window(self.window)

    def hide(self):
        if self.window and w.is_visible(self.window):
            w.show_window(self.window, 0)
            self.dismissed_at = time.monotonic()

    def box(self, dc, rect, fill, radius=0, stroke=None):
        brush = w.solid_brush(fill)
        pen = w.create_pen(0, 1, stroke if stroke is not None else fill)
        old_brush, old_pen = w.select_object(dc, brush), w.select_object(dc, pen)
        try:
            w.round_rect(dc, rect.left, rect.top, rect.right, rect.bottom, self.p(radius * 2), self.p(radius * 2))
        finally:
            w.select_object(dc, old_brush)
            w.select_object(dc, old_pen)
            w.delete_object(brush)
            w.delete_object(pen)

    def text(self, dc, text, rect, size=12, weight=400, tone="text", flags=0x24):
        previous = w.select_object(dc, self.fonts[size, weight])
        w.text_color(dc, self.colors[tone])
        w.background_mode(dc, 1)
        try:
            w.draw_text(dc, text, len(text), C.byref(rect), flags | 0x800)  # DT_NOPREFIX: show literal '&'.
        finally:
            w.select_object(dc, previous)

    def paint(self, dc):
        g, colors, snapshot = self.geometry, self.colors, self.snapshot
        w.fill_rect(dc, C.byref(self.rect(0, 0, WIDTH, g["height"])), self.brush)
        w.draw_icon(dc, self.p(14), self.p(14), self.header_icon, self.p(32), self.p(32), 0, None, 3)
        self.text(dc, "AgentTelemetry", self.rect(56, 11, WIDTH - 120, 20), 13, 600)
        status = snapshot["status"]
        title = "Needs attention" if self.warning else "Starting…" if status.startswith("Starting") else "Saving history…" if self.tray.quitting or status.startswith("Stopping") else "History imported" if status.startswith("History imported") else status
        tone = "warning" if self.warning else "good" if snapshot["requested"] else "muted"
        self.box(dc, self.rect(56, 37, 7, 7), colors[tone], 4)
        self.text(dc, title, self.rect(69, 31, WIDTH - 134, 18), 11, tone=tone, flags=0x8024)
        top = g["card"][1]
        self.box(dc, self.rect(*g["card"]), colors["card"], 12, colors["line"])
        self.text(dc, "TODAY", self.rect(27, top + 7, 100, 15), 11, 600, "muted")
        if snapshot["stale"]:
            self.text(dc, "Last refresh · may be out of date", self.rect(86, top + 7, PANEL_WIDTH - 84, 16), 10, 600, "warning", 0x26)
        tokens, spend = figures(snapshot)
        for x, label, value in ((27, "Tokens used", tokens), (WIDTH // 2 + 14, "Estimated spend", spend)):
            width = PANEL_WIDTH // 2 - 24
            self.text(dc, label, self.rect(x, top + 25, width, 17), 11, 600, "muted")
            self.text(dc, value, self.rect(x, top + 41, width, 29), 20 if len(value) < 10 else 17, 600, flags=0x8024)
        self.box(dc, self.rect(WIDTH // 2, top + 29, 1, 36), colors["line"])
        if self.warning:
            self.text(dc, status, self.rect(14, top + g["card"][3] + 10, PANEL_WIDTH, 34), 12,
                      tone="warning", flags=0x10)
        self.box(dc, self.rect(14, g["footer"] - 3, PANEL_WIDTH, 1), colors["line"])

    def paint_settings(self, dc):
        w.fill_rect(dc, C.byref(self.rect(0, 0, PANEL_WIDTH, self.geometry["settings_height"])), self.brush)
        view, rows = self.detail_view, self.detail_layout
        width = self.settings_width
        for kind, label in (("activity", "Recently active"), ("server", "Local servers")):
            top = rows[kind + "_heading_y"] - self.scroll
            bottom = rows[kind + "_link_y"] - self.scroll + 26
            self.box(dc, self.rect(0, top, width, bottom - top), self.colors["card"], 9, self.colors["line"])
            self.text(dc, label, self.rect(10, top + 5, 126, 18), 12, 600)
            if kind == "activity":
                self.text(dc, "Last 15 min", self.rect(10, top + 21, 120, 15), 10, tone="muted")
                count = len(view["sessions"])
                summary = "%d session%s" % (count, "" if count == 1 else "s")
            else:
                summary = "%d running" % sum(row["state"] == "running" for row in view["servers"])
            if not view[kind + "_status"]:
                self.text(dc, summary, self.rect(136, top + 5, width - 146, 18), 11, tone="muted", flags=0x26)
            else:
                self.text(dc, view[kind + "_status"],
                          self.rect(10, rows[kind + "_status_y"] - self.scroll, width - 20, 17), 11,
                          tone="warning" if view[kind + "_stale"] else "muted", flags=0x8024)
        if self.expanded:
            start = self.geometry["settings_start"] - self.scroll
            bottom = self.geometry["list_start"] - self.scroll - 10
            self.box(dc, self.rect(0, start, width, bottom - start), self.colors["card"], 9, self.colors["line"])
            self.text(dc, "Tray display", self.rect(9, start + 6, 112, 28), 12)
            self.text(dc, "Refresh interval", self.rect(9, start + 43, 112, 28), 12)

    def draw_detail(self, item):
        row = self.detail_rows.get(item.id)
        if not row:
            return
        rect = item.rect
        self.box(item.dc, rect, self.colors["hover" if item.state & 1 else "card"])
        width = self.settings_width - 41
        if row.get("tool"):
            self.text(item.dc, "›_" if not row["subagent"] else "↳", self.rect(4, 0, 17, 16), 11, 600,
                      tone="link" if row["subagent"] else "muted")
            self.text(item.dc, row["tool"], self.rect(23, 0, width, 16), 11, 600, flags=0x8024)
            self.text(item.dc, row["title"], self.rect(23, 16, width, 15), 11, tone="muted", flags=0x8024)
            self.text(item.dc, row["subtitle"], self.rect(23, 31, width, 15), 10, 600, "muted", 0x8024)
        elif row["subtitle"]:
            self.box(item.dc, self.rect(6, 14, 7, 7), self.colors["good" if row["running"] else "muted"], 4)
            self.text(item.dc, row["title"], self.rect(19, 1, width, 16), 11, 600, flags=0x8024)
            self.text(item.dc, row["subtitle"], self.rect(19, 17, width, 16), 10, tone="muted", flags=0x8024)
        else:
            self.text(item.dc, row["title"], self.rect(4, 0, self.settings_width - 20, row["height"]),
                      11, tone="muted", flags=0x8010)
        if item.state & 0x10:
            inset = self.p(2)
            focus = W.RECT(inset, inset, rect.right - inset, rect.bottom - inset)
            w.draw_focus(item.dc, C.byref(focus))

    def draw_preference(self, dc, label, checked, enabled):
        """Native button hit area with the same right-aligned switch for each preference."""
        x = self.settings_width - 16 - 38
        self.text(dc, label, self.rect(0, 0, x - 6, 26), 12,
                  tone="text" if enabled else "muted", flags=0x8024)
        active = checked and enabled
        self.box(dc, self.rect(x, 4, 36, 18), self.colors["accent" if active else "line"], 9)
        self.box(dc, self.rect(x + (20 if checked else 2), 6, 14, 14),
                 self.colors["on_accent" if active else "text"], 7)

    def draw_button(self, item):
        identifier, dc, rect = item.id - 100, item.dc, item.rect
        enabled = w.is_enabled(item.window)
        focused = bool(item.state & 0x10)
        pressed = bool(item.state & 1)
        tone = "text" if enabled else "muted"
        self.box(dc, rect, self.colors["card" if identifier in (5, 6, 7, 10, 11) else "bg"])
        if identifier == 2:
            on = self.snapshot["requested"]
            track = self.rect(5, 5, 40, 20)
            self.box(dc, track, self.colors["accent"] if on and enabled else self.colors["line"], 10)
            self.box(dc, self.rect(27 if on else 7, 7, 16, 16), self.colors["on_accent"] if on and enabled else self.colors["text"], 8)
        elif identifier in (5, 6):
            checked = self.tray.settings.get("auto_start", False) if identifier == 5 else self.tray.login_enabled()
            title = "Open at login" if identifier == 6 else "Start monitoring automatically"
            self.draw_preference(dc, title, checked, enabled)
        elif identifier in (10, 11):
            selected = (self.tray.settings.get("display", "icon") == "icon") == (identifier == 10)
            self.box(dc, rect, self.colors["hover"] if selected else self.colors["bg"], 5, self.colors["line"])
            self.text(dc, "Icon" if identifier == 10 else "Numbers", rect, 12, 600 if selected else 400, tone, 0x25)
        elif identifier == 1:
            self.box(dc, rect, self.colors["accent"] if enabled else self.colors["line"], 6)
            self.text(dc, "Open dashboard  ↗", rect, 12, 600, "on_accent" if enabled else "muted", 0x25)
        elif identifier in (13, 14):
            self.box(dc, rect, self.colors["hover"] if pressed else self.colors["card"])
            label = "View sessions  ↗" if identifier == 14 else "Manage all servers  ↗"
            self.text(dc, label, rect, 11, 600, "link" if enabled else "muted", 0x25)
        elif identifier in (7, 12):
            self.box(dc, rect, self.colors["hover"] if pressed else self.colors["bg"], 7, self.colors["line"])
            self.text(dc, self.labels[identifier], rect, 12, 600, tone, 0x25)
        elif identifier == 9:
            self.text(dc, "⚙  Settings", rect, 12, 600, tone)
            self.text(dc, "⌃" if self.expanded else "⌄", self.rect(PANEL_WIDTH - 26, 0, 24, 32), 15, 600, tone, 0x25)
        else:
            if pressed:
                self.box(dc, rect, self.colors["hover"], 5)
            label = self.labels[identifier]
            if identifier == 3:
                label = "↻  Refresh now"
            if identifier == 8 and not self.tray.quitting:
                label = "⏻  Quit AgentTelemetry"
            self.text(dc, label, rect, 12, tone="muted" if identifier in (3, 8) or not enabled else "text",
                      flags=0x26 if identifier == 8 else 0x24)
        if focused:
            inset = W.RECT(rect.left + self.p(2), rect.top + self.p(2), rect.right - self.p(2), rect.bottom - self.p(2))
            w.draw_focus(dc, C.byref(inset))

    def command(self, identifier):
        if identifier == 9:
            self.expanded = not self.expanded
            self.scroll = 0
            self.update(force=True)
        elif identifier in (10, 11):
            self.tray.settings["display"] = "icon" if identifier == 10 else "numbers"
            self.tray.save_settings()
            self.tray.update_icon()
            self.update(force=True)
        elif identifier in (1, 7, 13, 14):
            self.hide()
            self.tray.command(identifier)
        else:
            self.tray.command(identifier)
            self.update(force=True)

    def window_proc(self, window, message, wparam, lparam):
        try:
            if message == 0x318 and hasattr(self, "geometry"):  # WM_PRINTCLIENT for fixture screenshots.
                (self.paint_settings if window == self.panel else self.paint)(wparam)
                return 0
            if message == 0xf and hasattr(self, "geometry"):
                paint = w.PAINTSTRUCT()
                dc = w.begin_paint(window, C.byref(paint))
                try:
                    (self.paint_settings if window == self.panel else self.paint)(dc)
                finally:
                    w.end_paint(window, C.byref(paint))
                return 0
            if message == 0x14:
                return 1  # Paint fills the complete background, avoiding flicker.
            if message == 0x2b:
                item = C.cast(lparam, C.POINTER(w.DRAWITEMSTRUCT)).contents
                if item.type == 3:  # ODT_COMBOBOX
                    self.box(item.dc, item.rect, self.colors["hover"] if item.state & 1 else self.colors["card"])
                    if item.item < len(INTERVALS):
                        rect = W.RECT(item.rect.left + self.p(7), item.rect.top, item.rect.right, item.rect.bottom)
                        self.text(item.dc, INTERVALS[item.item][1], rect, 12)
                elif item.id in self.detail_rows:
                    self.draw_detail(item)
                else:
                    self.draw_button(item)
                return 1
            if window == self.panel and message in (0x115, 0x20a):
                limit = max(0, self.geometry["settings_content_height"] - self.geometry["settings_height"])
                if message == 0x20a:
                    delta = C.c_short((wparam >> 16) & 0xffff).value
                    self.scroll -= int(delta / 120) * 24
                else:
                    code = wparam & 0xffff
                    if code in (0, 1, 2, 3):
                        self.scroll += (-1 if code in (0, 2) else 1) * (24 if code in (0, 1) else self.geometry["settings_height"])
                    elif code in (4, 5):
                        info = w.SCROLLINFO(C.sizeof(w.SCROLLINFO), 0x10, 0, 0, 0, 0, 0)
                        w.get_scroll(self.panel, 1, C.byref(info))
                        self.scroll = info.track
                    elif code in (6, 7):
                        self.scroll = 0 if code == 6 else limit
                self.scroll = min(max(0, self.scroll), limit)
                self.place_settings()
                return 0
            if message == 0x111:
                identifier, event = wparam & 0xffff, (wparam >> 16) & 0xffff
                # Native IDs deliberately avoid IDOK/IDCANCEL. Otherwise Escape
                # routes to the monitoring button when it happens to have ID 2.
                if identifier == 2 and not lparam:
                    self.hide()
                    return 0
                if 100 < identifier < 120:
                    identifier -= 100
                if window == self.panel and (event == 6 or (identifier == 20 and event == 3)):
                    # Tab into a clipped setting scrolls it into view.
                    row = self.detail_rows.get(identifier)
                    setting_start = self.geometry.get("settings_start") or 0
                    top = row["top"] if row else self.setting_tops(setting_start).get(identifier)
                    item_height = row["height"] if row else 22 if identifier in (13, 14) else 28
                    if top is not None:
                        viewport = self.geometry["settings_height"]
                        if top < self.scroll:
                            self.scroll = top
                        elif top + item_height > self.scroll + viewport:
                            self.scroll = top + item_height - viewport
                        self.place_settings()
                    return 0
                if identifier == 20 and event == 1:
                    selected = w.send(self.combo, 0x147, 0, 0)
                    if 0 <= selected < len(INTERVALS):
                        self.tray.submit("interval", INTERVALS[selected][0])
                        self.update(force=True)
                elif identifier in self.controls and event == 0:
                    self.command(identifier)
                elif identifier in self.detail_rows and event == 0:
                    self.hide()
                    self.tray.command(14 if identifier < 203 else 13)
                return 0
            if message == 6 and wparam & 0xffff == 0 and window == self.window:
                # Owned dropdown windows do not count as leaving the popover.
                if not lparam or w.get_ancestor(lparam, 3) != w.get_ancestor(self.window, 3):
                    self.hide()
                return 0
            if message == 0x10:
                self.hide()
                return 0
            if message == 0x2e0 and self.window:
                self.scale = (wparam & 0xffff) / 96
                self._fonts()
                self.update(force=True)
                return 0
            if message in (0x1a, 0x31a) and hasattr(self, "brush"):
                self.colors = palette(self.dark)
                w.delete_object(self.brush)
                self.brush = w.solid_brush(self.colors["bg"])
                self.update(force=True)
                return 0
            if message in (0x133, 0x134, 0x138) and hasattr(self, "brush"):
                w.text_color(wparam, self.colors["text"])
                w.background_color(wparam, self.colors["bg"])
                return self.brush
        except Exception as error:
            self.error = error
            traceback.print_exc()
            # Avoid opening a recursive error dialog from inside WM_PAINT.
            if self.window and not self.tray.self_test:
                w.post(self.tray.window, 0x8003, 0, 0)
        return w.default_proc(window, message, wparam, lparam)

    def close(self):
        if self.window:
            w.destroy_window(self.window)
            self.window = None
        for font in self.fonts.values():
            w.delete_object(font)
        self.fonts.clear()
        w.delete_object(self.brush)
        w.destroy_icon(self.header_icon)
