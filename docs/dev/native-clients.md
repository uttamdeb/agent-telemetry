# Native clients and installation

The macOS and Windows clients, title edits, packaging and release downloads (v2.0 onwards).

`python3 install.py` (macOS) / `python install.py` (Windows) detects the OS and installs
the corresponding native client for this user; `--no-launch` opts out of opening it.
macOS requires Swift/macOS SDK for source building and bundles hash-pinned CPython.
Windows uses Python `ctypes` and native Win32 APIs, with the installed `pythonw.exe`;
no third-party GUI dependency. Linux stays on the existing browser workflow.

- `native.py` owns the installed-client manifest, launch/quit requests and heartbeat
  protocol in the separate **AgentTelemetryNative** application-support directory.
  Do not put those files into the ledger directory: import requires an empty destination.
  Original-title backups live here in `session-title-backups/` (private metadata only,
  never token/prompt history). `session_names.py` implements confirmed source edits:
  Claude appends its native `custom-title` record; Codex uses the official local
  `thread/read` / `thread/name/set` API, never starts/resumes a thread or model turn;
  OpenCode updates only the title columns of recognized SQLite session tables in one
  transaction. Unknown/generated schemas or title triggers are refused. Remote,
  missing and unverified source formats cannot be edited. Tools without a safe title
  edit (Copilot, Cursor, Claude Desktop, Antigravity, Hermes, OpenClaw, OpenCode's JSON
  storage) and Claude subagents get an AgentTelemetry-only display name instead
  (`SN.display_scope`): private, in `session-display-names.json`, never in the ledger
  or peer exports, and their files are never written. Codex's program comes from
  `native.codex_executable()`, never a bare `shutil.which`: a service the Mac or Windows
  app starts has no shell PATH, and Codex's own installs rarely put theirs on it, so every
  Codex session read "CLI required" in the app. `codex_candidates` follows the Pro
  connector's order (`codex-bin.ts`): `CODEX_BIN`, PATH (npm's `codex.js` launcher link
  swapped for its native program, which needs no node), the Windows Store app (its
  `PackageRootFolder` in the per-user package registry, then its copies under
  `%LOCALAPPDATA%\OpenAI\Codex\bin`), OpenAI's installer (`%LOCALAPPDATA%\Programs\OpenAI\Codex\bin`,
  `<CODEX_HOME>/packages/standalone/current` and its releases), editor extensions newest
  first, then Windows npm, winget and Scoop, or ChatGPT.app, `~/.local/bin`, Homebrew and
  npm under the usual prefixes and nvm, asdf, mise, fnm, Volta and Bun. Accounts' Codex lookup uses it too. UI/POST targets use FULL
  native ids (`rename_id`), never the eight-character ids shown in the table.
  `POST /api/session-name` goes through `_csrf_ok()`: preview returns a one-use,
  five-minute ticket; writing requires that ticket and explicit warning confirmation.
  Re-check title/file state after confirmation; back up previous metadata before any
  write. Never rewrite a usage transcript or rebuild the ledger for a title edit.
  A Claude session that Claude Code is running is refused at preview and again before
  the write (`claude_running`): it re-appends its in-memory name on its next turn.
  It reads only `<config>/sessions/<pid>.json` beside the transcript's `projects/`,
  for this computer's `pidDomain`, a live pid and a matching POSIX `procStart`.
  Never `os.kill` a pid on Windows (it terminates); use `OpenProcess`.
  Source-derived title edits/display capability fields do not change aggregate shape.
- `windows/tray.py` owns the notification icon and serialized worker queue;
  `windows/popover.py` renders the native counterpart of macOS `StatusMenu` using
  standard button/combobox HWNDs, with theme/DPI support, clipped scrollable settings
  and a fixed footer. `windows/presentation.py` holds portable layout/date/position logic;
  `windows/win32.py` holds typed ctypes bindings. Bind each API overload independently
  (`dll[name]`), because `getattr` caches a shared object whose argtypes can be overwritten.
  The installer explicitly includes these modules and `windows/assets/*.ico` by name.
  `windows/monitor.py` owns testable backend attachment, ownership, stale summaries and import.
- `macos/AgentTelemetryMac` owns SwiftUI/AppKit UI, app-owned Python and WKWebView.
  `NativeControl.swift` handles the same heartbeat/control-file protocol as Windows.
  Icon display reuses the installed app's full-color icon (copied before resizing on
  macOS, `AgentTelemetry.ico` on Windows), including both popover headers.
  Keep the optional numeric display and monitoring status tooltip/accessibility labels.
- Web Settings uses `GET/POST /api/native` to launch/quit the installed client. Its
  running status requires a live matching heartbeat. A pending/failed launch is not running.
  Both clients attach to port 7878. Closing a client never terminates an attached backend.
- `GET/POST /api/sync` is the shared display clock/interval (0, 15, 60, 300, 900 seconds;
  default 15). POST uses `_csrf_ok()`. Preferences live in AgentTelemetryNative;
  ledger parsing still follows `--interval`. Clients sample the tiny clock once a second
  and fetch figures only on changed ticks; Manual still listens for explicit refreshes.
  HTTP data and summary share a serialized snapshot per tick, under the parser lock.
  Manual refresh, cache actions and device actions invalidate it. Never save it in the ledger.
  Retry failed payloads on the same tick and discard superseded async results. Changing
  cadence must not restart a backend or reload a WebView. Older services use independent
  polling until upgraded. Native figures represent unfiltered Today, including peers.
- Windows gracefully shuts down only its owned backend using `POST /api/shutdown`,
  JSON/same-origin CSRF validation **and** a random `AGENT_TELEMETRY_CONTROL_TOKEN`
  supplied only in that child's environment. Never expose this token in health, data,
  logs or release assets. Standalone services have no token and reject this endpoint.
- Open at Login and automatic monitoring are optional and off by default. The
  explicit installer/web launch starts monitoring for that launch without changing defaults.
- Keep backend, parser and ledger schema identical across clients. No cache-version bump
  for UI/installation-only changes; no `--rebuild` for routine upgrades.
- Combine `@Published` emits in `willSet`: render the incoming summary/status, not an
  immediate reread. Check lifecycle/cancellation **after** every readiness await.
- Keep last successful figures but mark failures stale and retry. Preserve the WebView's
  current query/hash across polling changes and app-owned backend restarts.
- When the web page's process ends (memory reclaimed, or a crash), both clients load the page
  again where it was. If it stops again within 30 seconds of that reload, they stop retrying:
  Windows opens the browser (`process_failure_action`), macOS shows a short note with a
  Reload link (`PageRecovery`). Never loop reloads.
- Windows visual changes require `python tests/run_windows_native.py --screenshots
  windows-ui-fixtures` on Windows and inspection of its mock-data render artifacts.
  An accepted Shell notification icon or successful HWND creation does not prove a
  readable panel. Cover both themes, 100/150/200% scale, collapse/expand, keyboard,
  outside dismissal, stale/retry and graceful-saving states. No real ledger in screenshots.
- Keep retries alive when cadence changes during an outage. Windows queued work carries
  a monotonically increasing UI intent; an older operation cannot undo a newer Start/Stop.
  Keep the closing client's heartbeat alive until its owned backend has saved and exited,
  so a web launch cannot race a slow shutdown. Never force-kill it to meet a timeout.
- Packaging must traverse nested Mach-O files with NUL-delimited filenames, sign them
  before their app container, verify signatures and never bundle user data. The Windows
  install payload also uses an explicit allowlist. Local ad-hoc macOS builds are not
  a notarized public installer; signed distribution has a separate credential gate.

Checks: `python3 -m unittest discover -s tests`, `node tests/test_frontend.js`,
`swift build --package-path macos/AgentTelemetryMac`, `python3 tests/run_mac_native.py`,
and on Windows `python windows/tray.py --self-test` plus `python install.py --no-launch`.
CI runs backend/frontend checks on Linux, macOS and Windows and native checks on their OS.

Release downloads use `.github/workflows/release-downloads.yml`, dispatched against an
existing tag. It builds architecture-specific macOS DMGs and a Windows x64 EXE. The EXE
uses Inno Setup only at build time and bundles hash-pinned CPython with the unchanged
release-tag backend/UI allowlist. The runtime is CPython 3.15.2 (`PYTHON_VERSION` in
`windows/installer/build.py`; the macOS app pins the same version in `package-app.sh`, and CI runs the
unit tests on 3.15 too). Its `python315._pth` (named for the version, or it is ignored) lists the app
folder BEFORE `python315.zip`: a
`._pth` stops Python adding the script's folder, and with the stdlib first `import antigravity` found
the stdlib's xkcd module (it opens a browser), so the backend could not start. Keep it first, and keep
`antigravity` the only top-level module named like a stdlib one (`test_release_packaging.py`). One-click updates from the dashboard run the downloaded installer silently with
`/RELAUNCH=1` after the tray quits (`windows/self_update.py`; see
[dashboard.md](dashboard.md#version-and-self-update)). `windows/installer/register_install.py` registers app
controls, preserves an existing owned login opt-in, and guards installation/uninstall
against a live or closing client; it never deletes the ledger or preferences. The tray starts the
backend with the version `build.py` wrote into `BUILD-INFO.json` (`build_version()` in
`windows/monitor.py`), so a beta EXE reports `2.3.7-beta.2`, not `2.3.7`; with the bare number the
update check took a beta for the finished release and never offered that version's later builds.
A source install has no `BUILD-INFO.json` and reports `APP_VERSION`, which the version bump updates. Run
`tests/run_windows_installer.py` on Windows to verify install, packaged Win32 UI, upgrade,
running-client refusal and uninstall against mock archived data; supply the release
version, source commit and cache version as expected values. CI reads all three from the
release tag checkout so verification stays correct as releases advance. CI uploads artifacts only;
release publication remains explicit. Label these unsigned/unnotarized downloads
accurately. Keep the existing public tag intact when adding packaging metadata/assets.

## First launch of the unsigned apps (the guide with pictures)

The macOS and Windows builds are not code-signed or notarized, so Gatekeeper and SmartScreen stop the first open.
The guide is one set of simplified SVG mockups (our own drawing: no Apple or Microsoft logos or artwork; the text in
them is the systems' own wording, ring and number on the control to press):

| Where | What |
|---|---|
| `docs/assets/first-launch/<scene>-light.svg` and `-dark.svg` | README `<picture>` sources (reads on GitHub's light and dark) |
| `website/assets/first-launch/<scene>.svg` | the landing page's dark theme (identical to the `-dark` files) |
| `README.md` "First launch on macOS and Windows" | collapsible section, linked from the unsigned sentence |
| `website/index.html` `#first-launch-macos`, `#first-launch-windows` | one disclosure inside each download card |

Scenes: `mac-not-opened`, `mac-open-anyway`, `mac-confirm`, `mac-password`, `win-protected`, `win-run-anyway`. Every
step also has its written instruction beside the picture, and every picture has alt text. Wording checked against
Apple Support (Open an app by overriding security settings; Safely open apps on your Mac), Apple Developer News
("Updates to runtime protection in macOS Sequoia") and Microsoft Learn (SmartScreen reputation). Do not teach
Control-click then Open: Apple removed it for unnotarized apps in macOS 15. The files are generated by the Pro
repository's `pro/scripts/build-first-launch-svgs.mjs`; `tests/test_first_launch_guide.js` keeps the pictures, links
and wording in step. When the builds are signed and notarized, remove the section, the disclosures and the notes.

## Menu layout

Both panels are 310 logical units wide. Keep the native Mac popover material visible.
Only screenshot fixtures add an opaque backing. The SwiftUI host and its fixture use
`MenuBarPopoverLayout.width`. Win32 derives the inner width from `PANEL_WIDTH`.
Settings opens above the activity and server cards. Each Windows card owns its
navigation link and scrolls it into view on keyboard focus. Windows keeps their positions
relative to `list_start` so an extended form, keyboard focus and the scroll viewport
agree. Keep the dashboard and quit actions outside that viewport. Downstream clients
can reserve extra rows with `top_extra` and `form_extra`.

## The Mac dashboard window while it starts

Until the service answers, the dashboard window shows `StartingView` (`StartingView.swift`), not the page.
It has no Start button. A window that opens on a stopped service starts it. A Resume or Try again button
appears only after a pause the user chose from the menu, or after a failure.
- **Theme.** It uses the dashboard's own colours (`StartingTheme`, copied from `static/app.css`): ink and
  paper, the brand mark from `index.html`, the green live dot and its 2.6 s pulse, and the release notes' ✦
  green. Keep them in step with `app.css`.
- **Real progress.** `BackendController.drain` passes the service's stderr to `StartupOutputReader`, which
  reads three lines from `dashboard.py`:
  - `[init] parsing local logs` (the reading has begun);
  - `\r[scan] N/M files...` (one every five logs, and the last);
  - `[init] N files in` (done).
- **Keeping the format.** `tests/test_startup_progress.py` and `tests/MacNativeRegression.swift` pin it.
  Change the wording only together with the reader.
- **No numbers** come from a service the app didn't start, because it prints nothing here. The bar then sweeps.
- **Reduce Motion** stops the animation.
- **Pro build.** Pro's Mac staging copies this file, so add it to the allowlist in `pro/scripts/stage-macos.mjs`.
