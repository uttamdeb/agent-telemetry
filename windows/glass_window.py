"""The Windows dashboard window, with an Evergreen WebView2 over DWM Acrylic."""

import ctypes as C
from ctypes import wintypes as W
import json
import logging
import sys
import time
from urllib.parse import urlsplit, urlunsplit
import webbrowser

from . import webview2


_LOG = logging.getLogger(__name__)
_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
_THEME_MODES = ("auto", "light", "dark")
_STYLE = 0x00CF0000  # WS_OVERLAPPEDWINDOW; keep the standard non-client frame.
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_SYSTEMBACKDROP_TYPE = 38
_DWMSBT_TRANSIENTWINDOW = 3
_WM_APP_WEBVIEW_FAILED = 0x8001
_INIT_TIMER = 1
_RELOAD_WINDOW = 30.0  # seconds; a renderer that dies again this soon is not reloaded


def _http_parts(url):
    if not isinstance(url, str) or any(char.isspace() or ord(char) < 32 or char == "\\" for char in url):
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme in ("http", "https") and parts.hostname and parts.username is None
                and parts.password is None and parts.port != 0):
            return parts
    except ValueError:
        pass
    return None


def dashboard_origin(url):
    parts = _http_parts(url)
    if parts and parts.scheme == "http" and parts.hostname == "127.0.0.1":
        return f"http://127.0.0.1:{parts.port or 80}"
    return None


def navigation_action(origin, url, *, main_frame=True, new_window=False):
    if not origin or _http_parts(url) is None:
        return "cancel"
    if not new_window and dashboard_origin(url) == origin:
        return "allow"
    return "browser" if main_frame else "cancel"


def theme_message(origin, source, value):
    return value if origin and dashboard_origin(source) == origin and value in _THEME_MODES else None


def process_failure_action(kind, since_reload=None):
    # COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED / RENDER_PROCESS_EXITED.
    # A page that crashes again right after its reload falls back rather than reloading forever.
    if kind == 1 and since_reload is not None and since_reload < _RELOAD_WINDOW:
        return "fallback"
    return {0: "fallback", 1: "reload"}.get(kind)


def glass_available(build, read_setting, high_contrast):
    return (build >= 22621 and read_setting("EnableTransparency", 1) != 0
            and not high_contrast())


def _read_setting(name, default):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
            value, kind = winreg.QueryValueEx(key, name)
            return value if kind == winreg.REG_DWORD else default
    except OSError:
        return default


def _native_url(url):
    # In nativeApp mode views.js pauses its timers while hidden and refreshes
    # on visibilitychange. WebView2's controller visibility supplies that event.
    parts = urlsplit(url)
    query = "&".join(part for part in parts.query.split("&")
                     if part and part.partition("=")[0] != "nativeApp")
    return urlunsplit(parts._replace(query=f"{query}&nativeApp=1" if query else "nativeApp=1"))


def _document_script(origin):
    return """
(() => {
  if (window !== window.top || location.origin !== new URL(%s).origin) return;
  function attach() {
    const root = document.documentElement;
    if (!root) return false;
    root.classList.add('native-glass');
    let last;
    function postTheme() {
      const mode = root.getAttribute('data-theme') || 'auto';
      if (mode !== last) {
        last = mode;
        window.chrome.webview.postMessage(mode);
      }
    }
    new MutationObserver(postTheme).observe(root, {attributes: true, attributeFilter: ['data-theme']});
    postTheme();
    return true;
  }
  if (!attach()) {
    const observer = new MutationObserver(() => { if (attach()) observer.disconnect(); });
    observer.observe(document, {childList: true});
  }
})();
""" % json.dumps(origin)


if sys.platform == "win32":
    from . import win32 as w

    class _Margins(C.Structure):
        _fields_ = [(side, C.c_int) for side in ("left", "right", "top", "bottom")]

    class _MinMaxInfo(C.Structure):
        _fields_ = [(field, W.POINT) for field in
                    ("reserved", "max_size", "max_position", "min_track_size", "max_track_size")]

    _client_rect = w.api(w.U, "GetClientRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
    _load_cursor = w.api(w.U, "LoadCursorW", W.HANDLE, W.HINSTANCE, C.c_void_p)
    _foreground_window = w.api(w.U, "GetForegroundWindow", W.HWND)
    _is_minimized = w.api(w.U, "IsIconic", W.BOOL, W.HWND)
    _kill_timer = w.api(w.U, "KillTimer", W.BOOL, W.HWND, C.c_size_t)


def _high_contrast():
    info = w.HIGHCONTRAST()
    info.size = C.sizeof(info)
    return not w.system_parameters(0x42, info.size, C.byref(info), 0) or bool(info.flags & 1)


class DashboardWindow:
    """One dashboard per host. Call open and close from the HWND message loop.

    open returns False if the caller should use its fallback now. An accepted
    request may still fail asynchronously; the fallback callback receives its URL.
    """

    def __init__(self, data_dir, icon, *, fallback=webbrowser.open, external=webbrowser.open,
                 find_runtime=webview2.find_runtime):
        self.data_dir = data_dir
        self.icon = icon
        self.fallback, self.external = fallback, external
        self.find_runtime = find_runtime
        self.window = None
        self.webview = None
        self.request = None
        self.origin = None
        self.mode = "auto"
        self.ready = False
        self.failed = False
        self.callback = None
        self.reloaded_at = None

    def open(self, url, *, eligible=lambda: True):
        origin = dashboard_origin(url)
        if sys.platform != "win32" or not origin:
            return False
        try:
            if not glass_available(sys.getwindowsversion().build, _read_setting, _high_contrast):
                self.close()
                return False
            if self.window and origin == self.origin and not self.failed:
                self.request = (url, eligible)
                if self.ready:
                    self.webview.navigate(_native_url(url))
                    self._show()
                return True
            self.close()
            runtime = self.find_runtime()
            if not runtime:
                return False
            self.request = (url, eligible)
            self.origin = origin
            self._create()
            self.webview = webview2.WebView(self.window, self._controller_ready, self._failed,
                                           self._navigate, self._new_window, self._theme,
                                           self._process_failed)
            self.webview.start(runtime, self.data_dir)
            return True
        except (AttributeError, OSError, ValueError) as error:
            _LOG.warning("Native dashboard unavailable: %s", error)
            self.close()
            return False

    def _create(self):
        if self.callback is None:
            # Resolve newer APIs only after eligibility checks, so importing
            # the app cannot prevent the browser fallback on older Windows.
            self._window_dpi = w.api(w.U, "GetDpiForWindow", W.UINT, W.HWND)
            dwm = C.WinDLL("dwmapi", use_last_error=True)
            self._dwm_set = w.api(dwm, "DwmSetWindowAttribute", C.c_long,
                                  W.HWND, W.DWORD, C.c_void_p, W.DWORD)
            self._extend_frame = w.api(dwm, "DwmExtendFrameIntoClientArea", C.c_long,
                                       W.HWND, C.POINTER(_Margins))
        instance = w.get_module(None)
        if self.callback is None:
            callback = w.WNDPROC(self._procedure)
            name = f"AgentTelemetryDashboard_{id(self):x}"
            window_class = w.WNDCLASS(0, callback, 0, 0, instance, self.icon,
                                      _load_cursor(None, 32512), w.stock_object(4), None, name)
            if not w.register_class(C.byref(window_class)):
                raise C.WinError(C.get_last_error())
            self.callback, self.class_name = callback, name
        default = -2147483648  # CW_USEDEFAULT
        self.window = w.create_window(0, self.class_name, "AgentTelemetry", _STYLE,
                                      default, default, default, default,
                                      None, None, instance, None)
        if not self.window:
            raise C.WinError(C.get_last_error())
        self._appearance()
        self._set_attribute(_DWMWA_SYSTEMBACKDROP_TYPE, _DWMSBT_TRANSIENTWINDOW)
        webview2.check(self._extend_frame(self.window, C.byref(_Margins(-1, -1, -1, -1))),
                       "DwmExtendFrameIntoClientArea")
        if not w.set_timer(self.window, _INIT_TIMER, 15000, None):
            raise C.WinError(C.get_last_error())

    def _set_attribute(self, attribute, value):
        argument = C.c_int(value)
        webview2.check(self._dwm_set(self.window, attribute, C.byref(argument), C.sizeof(argument)),
                       f"DwmSetWindowAttribute({attribute})")

    def _appearance(self):
        dark = (self.mode == "dark"
                or self.mode == "auto" and _read_setting("AppsUseLightTheme", 1) == 0)
        self._set_attribute(_DWMWA_USE_IMMERSIVE_DARK_MODE, dark)

    def _controller_ready(self):
        self._resize()
        self.webview.add_document_script(_document_script(self.origin), self._script_ready)

    def _script_ready(self):
        url, eligible = self.request
        if not eligible():
            # Close only after the WebView2 callback has returned.
            w.post(self.window, _WM_APP_WEBVIEW_FAILED, 0, 0)
            return
        self.webview.navigate(_native_url(url))
        _kill_timer(self.window, _INIT_TIMER)
        self.ready = True
        self._show()

    def _show(self):
        w.show_window(self.window, 9 if _is_minimized(self.window) else 5)
        w.foreground(self.window)
        self.webview.set_visible(True)
        if _foreground_window() == self.window:
            self.webview.move_focus()

    def _resize(self):
        rect = W.RECT()
        if not _client_rect(self.window, C.byref(rect)):
            raise C.WinError(C.get_last_error())
        self.webview.set_bounds(rect)

    def _navigate(self, uri, main_frame):
        action = navigation_action(self.origin, uri, main_frame=main_frame)
        if action == "browser":
            self.external(uri)
        return action == "allow"

    def _new_window(self, uri):
        if navigation_action(self.origin, uri, new_window=True) == "browser":
            self.external(uri)

    def _theme(self, source, value):
        mode = theme_message(self.origin, source, value)
        if mode is not None and mode != self.mode:
            self.mode = mode
            self._appearance()

    def _process_failed(self, kind):
        now = time.monotonic()
        since = None if self.reloaded_at is None else now - self.reloaded_at
        action = process_failure_action(kind, since)
        if action == "fallback":
            self._failed(OSError("The WebView2 browser process exited" if kind == 0
                                 else "The WebView2 page crashed again after a reload"))
        elif action == "reload" and not self.failed:
            self.reloaded_at = now
            self.webview.reload()

    def _failed(self, error):
        if self.window and not self.failed:
            self.failed = True
            _LOG.warning("Native dashboard unavailable: %s", error)
            w.post(self.window, _WM_APP_WEBVIEW_FAILED, 1, 0)

    def _use_fallback(self):
        request = self.request
        self.close()
        if request and request[1]():
            self.fallback(request[0])

    def close(self):
        if self.window:
            w.destroy_window(self.window)

    def _destroyed(self):
        self.window = None
        self.ready, self.failed = False, False
        self.mode, self.origin, self.request = "auto", None, None
        self.reloaded_at = None
        view, self.webview = self.webview, None
        if view:
            try:
                view.close()
            except OSError as error:
                _LOG.warning("Native dashboard close: %s", error)

    def _procedure(self, window, message, wparam, lparam):
        try:
            if message == 0x02e0:  # WM_DPICHANGED
                rect = W.RECT.from_address(lparam)
                w.set_position(window, None, rect.left, rect.top, rect.right - rect.left,
                               rect.bottom - rect.top, 0x14)  # NOZORDER | NOACTIVATE
                return 0
            if message == 0x24:  # WM_GETMINMAXINFO
                dpi = self._window_dpi(window) or 96
                point = _MinMaxInfo.from_address(lparam).min_track_size
                point.x, point.y = (760 * dpi + 48) // 96, (560 * dpi + 48) // 96
                return 0
            if message == 0x2:  # WM_DESTROY
                self._destroyed()
                return 0
            if message == _WM_APP_WEBVIEW_FAILED:
                if wparam:
                    self._use_fallback()
                else:
                    self.close()
                return 0
            if message == 0x113 and wparam == _INIT_TIMER:  # WM_TIMER
                self._failed(TimeoutError("WebView2 did not initialize within 15 seconds"))
                _kill_timer(window, _INIT_TIMER)
                return 0
            if message == 0x1a and self.window:  # WM_SETTINGCHANGE
                if not glass_available(sys.getwindowsversion().build, _read_setting, _high_contrast):
                    self._failed(OSError("Acrylic is no longer enabled"))
                elif self.mode == "auto" and lparam and C.wstring_at(lparam) == "ImmersiveColorSet":
                    self._appearance()
            if self.webview and self.webview.controller and not self.failed:
                if message == 0x5:  # WM_SIZE
                    if wparam != 1:  # SIZE_MINIMIZED
                        self._resize()
                    if self.ready:
                        self.webview.set_visible(wparam != 1)
                elif message == 0x3:  # WM_MOVE
                    self.webview.moved()
                elif message == 0x7 and self.ready:  # WM_SETFOCUS
                    self.webview.move_focus()
        except (AttributeError, OSError, ValueError) as error:
            self._failed(error)
        return w.default_proc(window, message, wparam, lparam)
