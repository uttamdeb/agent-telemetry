"""Small ctypes host for the installed Evergreen WebView2 runtime."""

import ctypes as C
from ctypes import wintypes as W
import logging
import os
from pathlib import Path
import re
import sysconfig
import uuid


_CLIENT = r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_DLL = "EmbeddedBrowserWebView.dll"
_LOG = logging.getLogger(__name__)


def registry_version(machine):
    import winreg
    root = winreg.HKEY_LOCAL_MACHINE if machine else winreg.HKEY_CURRENT_USER
    flags = winreg.KEY_READ | (winreg.KEY_WOW64_32KEY if machine else 0)
    try:
        with winreg.OpenKey(root, _CLIENT, 0, flags) as key:
            value, _ = winreg.QueryValueEx(key, "pv")
        return value
    except OSError:
        return None


def find_runtime(read_version=registry_version, environ=None, is_file=Path.is_file, platform=None):
    environ = os.environ if environ is None else environ
    architecture = {"win-amd64": "x64", "win-arm64": "arm64", "win32": "x86"}.get(
        sysconfig.get_platform() if platform is None else platform)
    if not architecture:
        return None
    program_files = environ.get("ProgramFiles(x86)") or environ.get("ProgramFiles")
    for machine, root in ((False, environ.get("LOCALAPPDATA")), (True, program_files)):
        if not root:
            continue
        version = read_version(machine)
        if not isinstance(version, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", version):
            continue
        path = (Path(root) / "Microsoft" / "EdgeWebView" / "Application" / version
                / "EBWebView" / architecture / _DLL)
        if path.is_absolute() and is_file(path):
            return path
    return None


_HR = C.c_long
_PTR = C.c_void_p
_TOKEN = C.c_int64
_IUNKNOWN = uuid.UUID("00000000-0000-0000-c000-000000000046").bytes_le
_CONTROLLER2 = "c979903e-d4ca-4228-92eb-47ee3fa96eab"
_ENVIRONMENT_DONE = "4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d"
_CONTROLLER_DONE = "6c4819f3-c9b7-4260-8127-c9f5bde7f68c"
_SCRIPT_DONE = "b99369f3-9b11-47b5-bc6f-8e7895fcea17"
_NAVIGATION = "9adbe429-f36d-432b-9ddc-f8881fbd76e3"
_NEW_WINDOW = "d4c185fe-c81c-4989-97af-2d3fa7ab5651"
_WEB_MESSAGE = "57213f19-00e6-49fa-8e07-898ea01ecbd2"
_PROCESS_FAILED = "79e0aea4-990b-42d9-aa1d-0fcc2e5bc7f1"


class _Color(C.Structure):
    _fields_ = [(name, C.c_ubyte) for name in ("a", "r", "g", "b")]


def check(result, method):
    if result < 0:
        raise OSError(f"{method}: HRESULT 0x{result & 0xffffffff:08x}")


def _call(obj, slot, result, types=(), *args):
    table = C.cast(obj, C.POINTER(C.POINTER(_PTR)))[0]
    return C.WINFUNCTYPE(result, _PTR, *types)(table[slot])(obj, *args)


def _hr(obj, slot, method, types=(), *args):
    check(_call(obj, slot, _HR, types, *args), method)


def _out(obj, slot, method):
    value = _PTR()
    _hr(obj, slot, method, (C.POINTER(_PTR),), C.byref(value))
    if not value:
        raise OSError(f"{method}: empty result")
    return value


def _release(obj):
    _call(obj, 2, W.ULONG)


def _text(obj, slot, method, *, optional=False):
    from .win32 import free_id

    value = _PTR()
    result = _call(obj, slot, _HR, (C.POINTER(_PTR),), C.byref(value))
    try:
        if result < 0 and optional:
            return None
        check(result, method)
        return C.wstring_at(value) if value else None
    finally:
        if value:
            free_id(value)


class _Callback:
    """COM keeps the callback alive independently of its Python caller."""

    _referenced = {}

    def __init__(self, iid, signature, invoke, on_error):
        interfaces = (_IUNKNOWN, uuid.UUID(iid).bytes_le)
        references = 1
        function = C.WINFUNCTYPE

        @function(_HR, _PTR, _PTR, C.POINTER(_PTR))
        def query(this, interface, result):
            if not result:
                return -2147467261  # E_POINTER
            result[0] = None
            if not interface or C.string_at(interface, 16) not in interfaces:
                return -2147467262  # E_NOINTERFACE
            add_ref(this)
            result[0] = this
            return 0

        @function(W.ULONG, _PTR)
        def add_ref(this):
            nonlocal references
            references += 1
            return references

        @function(W.ULONG, _PTR)
        def release(this):
            nonlocal references
            references -= 1
            if references == 0:
                self._referenced.pop(this, None)
            return references

        @function(_HR, _PTR, *signature)
        def on_invoke(this, *args):
            try:
                invoke(*args)
            except Exception as error:
                on_error(error)
                return -2147467259  # E_FAIL
            return 0

        self._functions = (query, add_ref, release, on_invoke)
        self._vtable = (_PTR * 4)(*(C.cast(f, _PTR).value for f in self._functions))
        self._instance = C.cast(self._vtable, _PTR)
        self.pointer = C.addressof(self._instance)
        self._referenced[self.pointer] = self

    def release(self):
        self._functions[2](self.pointer)


class WebView:
    """The host and its callbacks are used exclusively on the parent HWND's STA."""

    def __init__(self, window, ready, failure, navigate, new_window, theme, process_failed):
        self.window = window
        self.ready, self.failure = ready, failure
        self.navigate_event, self.new_window_event, self.theme_event = navigate, new_window, theme
        self.process_failed_event = process_failed
        self.controller = self.core = None
        self.closed = False
        self.events = []

    def _with_callback(self, iid, signature, handler, call):
        callback = _Callback(iid, signature, handler, self._failed)
        try:
            return call(callback.pointer)
        finally:
            callback.release()

    def _failed(self, error):
        if not self.closed:
            self.failure(error)

    def start(self, runtime, data_dir):
        data_dir.mkdir(parents=True, exist_ok=True)
        # Evergreen entry point and argument order from jchv/go-webview2's loader
        # reference implementation (MIT): https://github.com/jchv/OpenWebView2Loader
        self._runtime = C.WinDLL(str(runtime))
        create = self._runtime["CreateWebViewEnvironmentWithOptionsInternal"]
        create.restype = _HR
        create.argtypes = (C.c_bool, C.c_int, W.LPCWSTR, _PTR, _PTR)
        self._with_callback(_ENVIRONMENT_DONE, (_HR, _PTR), self._environment_ready,
                            lambda callback: check(create(True, 0, str(data_dir), None, callback),
                                                   "Create WebView2 environment"))

    # Interface IDs and vtable slots follow build/native/include/WebView2.h
    # in the Microsoft.Web.WebView2 SDK (verified against 1.0.3650.58).
    def _environment_ready(self, result, environment):
        if self.closed:
            return
        check(result, "Initialize WebView2 environment")
        if not environment:
            raise OSError("WebView2 returned no environment")
        self._with_callback(_CONTROLLER_DONE, (_HR, _PTR), self._controller_ready,
                            lambda callback: _hr(environment, 3, "CreateCoreWebView2Controller",
                                                 (W.HWND, _PTR), self.window, callback))

    def _controller_ready(self, result, controller):
        if self.closed:
            if controller:
                _hr(controller, 24, "Close")
            return
        check(result, "Initialize WebView2 controller")
        if not controller:
            raise OSError("WebView2 returned no controller")
        _call(controller, 1, W.ULONG)  # Keep the callback's borrowed pointer.
        self.controller = controller
        iid = (C.c_ubyte * 16).from_buffer_copy(uuid.UUID(_CONTROLLER2).bytes_le)
        extended = _PTR()
        _hr(controller, 0, "Query ICoreWebView2Controller2", (_PTR, C.POINTER(_PTR)),
            iid, C.byref(extended))
        try:
            _hr(extended, 27, "put_DefaultBackgroundColor", (_Color,), _Color(0, 0, 0, 0))
        finally:
            _release(extended)
        self.core = _out(controller, 25, "get_CoreWebView2")
        settings = _out(self.core, 3, "get_Settings")
        try:
            _hr(settings, 12, "put_AreDevToolsEnabled", (W.BOOL,), False)
        finally:
            _release(settings)
        self._add_event(_NAVIGATION, 7, 8, self._navigation)
        self._add_event(_NAVIGATION, 17, 18, self._frame_navigation)
        self._add_event(_PROCESS_FAILED, 25, 26, self._process_failed)
        self._add_event(_WEB_MESSAGE, 34, 35, self._web_message)
        self._add_event(_NEW_WINDOW, 44, 45, self._new_window)
        self.ready()

    def _add_event(self, iid, add, remove, handler):
        token = _TOKEN()
        self._with_callback(iid, (_PTR, _PTR), handler,
                            lambda callback: _hr(self.core, add, "Register WebView2 event",
                                                 (_PTR, C.POINTER(_TOKEN)), callback, C.byref(token)))
        self.events.append((remove, token))

    def _navigation(self, sender, arguments):
        self._check_navigation(arguments, main_frame=True)

    def _frame_navigation(self, sender, arguments):
        self._check_navigation(arguments, main_frame=False)

    def _check_navigation(self, arguments, main_frame):
        # Fail closed if the COM argument cannot be decoded.
        _hr(arguments, 8, "put_Cancel", (W.BOOL,), True)
        uri = _text(arguments, 3, "get_Uri")
        if self.navigate_event(uri, main_frame):
            _hr(arguments, 8, "put_Cancel", (W.BOOL,), False)

    def _new_window(self, sender, arguments):
        _hr(arguments, 6, "put_Handled", (W.BOOL,), True)
        self.new_window_event(_text(arguments, 3, "get_Uri"))

    def _process_failed(self, sender, arguments):
        if not self.closed:
            kind = C.c_int()
            _hr(arguments, 3, "get_ProcessFailedKind", (C.POINTER(C.c_int),), C.byref(kind))
            self.process_failed_event(kind.value)

    def _web_message(self, sender, arguments):
        source = _text(arguments, 3, "get_Source")
        text = _text(arguments, 5, "TryGetWebMessageAsString", optional=True)
        self.theme_event(source, text)

    def add_document_script(self, script, ready):
        def complete(result, script_id):
            if not self.closed:
                check(result, "Register WebView2 document script")
                ready()

        self._with_callback(_SCRIPT_DONE, (_HR, W.LPCWSTR), complete,
                            lambda callback: _hr(self.core, 27, "AddScriptToExecuteOnDocumentCreated",
                                                 (W.LPCWSTR, _PTR), script, callback))

    def navigate(self, url):
        _hr(self.core, 5, "Navigate", (W.LPCWSTR,), url)

    def reload(self):
        _hr(self.core, 31, "Reload")

    def set_bounds(self, rect):
        _hr(self.controller, 6, "put_Bounds", (W.RECT,), rect)

    def set_visible(self, visible):
        _hr(self.controller, 4, "put_IsVisible", (W.BOOL,), visible)

    def move_focus(self):
        _hr(self.controller, 12, "MoveFocus", (C.c_int,), 0)

    def moved(self):
        _hr(self.controller, 23, "NotifyParentWindowPositionChanged")

    def close(self):
        self.closed = True
        if self.core:
            for slot, token in self.events:
                result = _call(self.core, slot, _HR, (_TOKEN,), token)
                if result < 0:
                    _LOG.debug("WebView2 event removal: HRESULT 0x%08x", result & 0xffffffff)
            self.events.clear()
        if self.controller:
            try:
                _hr(self.controller, 24, "Close")
            finally:
                if self.core:
                    _release(self.core)
                    self.core = None
                _release(self.controller)
                self.controller = None
