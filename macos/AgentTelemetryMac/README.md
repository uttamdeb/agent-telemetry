# AgentTelemetry for macOS

Download the Apple Silicon (`arm64`) or Intel (`x86_64`) DMG from the **Assets** section
of [GitHub Releases](https://github.com/uttamdeb/agent-telemetry/releases/latest),
open it and drag AgentTelemetry to Applications. Python is bundled; Swift and a terminal
are not needed to run the download. It requires macOS 13+. These builds are ad-hoc signed
and unnotarized; use System Settings → Privacy & Security → Open Anyway if macOS blocks
the first open ([pictures of each step](../../README.md#first-launch-on-macos-and-windows)). Developer ID signing/notarization is separate from these download builds.

For source installation, from the repository root, `python3 install.py` detects
macOS, builds and installs `~/Applications/AgentTelemetry.app`, then opens it.
`--no-launch` installs without opening; `--bundle PATH` installs a built app instead
of rebuilding. Existing ledgers are never removed or overwritten by installation.

Open the app from Finder or use **web Settings → Menu bar / system tray → Menu bar app**.
The toggle launches/quits the installed app and reports a real heartbeat. Open at Login
and automatic monitoring remain separate, off-by-default preferences. Installer/web
launch starts monitoring for that launch. An app opened manually offers Start monitoring.
Dragging a built app into Applications also works; opening it registers it for the toggle.

This is a SwiftUI menu-bar wrapper for the existing local AgentTelemetry dashboard. It starts the same Python standard-library server, keeps the dashboard in a `WKWebView`, and stores its cache under `~/Library/Application Support/AgentTelemetry`.

The dashboard window is translucent, like the menu-bar popover. `DashboardWindow` paints the popover's behind-window material (`GlassBackground`, kept lit when the window is inactive) and extends it under a transparent title bar. `DashboardWebView` turns off the web view's own background and adds `native-glass` to the page's `<html>` with a document-start script. `static/app.css` then drops the page background, tints the sidebar and cards, and frosts anything that floats over content. The same script posts the page's theme mode (`auto`, `light` or `dark`) to the app, which sets the window's appearance so the material matches the page. `auto` clears the appearance so that both follow macOS. The app accepts that message only from the dashboard's own origin. With Reduce transparency or Increase contrast turned on in macOS, the window and page keep their solid look. A browser never gets the class.

## Build a local app

Requirements: macOS 13 or later, Swift 5.8 or later, and a macOS SDK available through `xcrun` (the Xcode Command Line Tools SDK is enough for local builds; full Xcode is recommended for distribution).

From the repository root, run:

```sh
macos/AgentTelemetryMac/Scripts/package-app.sh
```

The script compiles for the current Mac architecture, downloads a pinned standalone CPython runtime, verifies its SHA-256, bundles only the dashboard source/assets it needs, and creates `macos/AgentTelemetryMac/build/AgentTelemetry-macos-<architecture>.dmg`. To use a previously downloaded matching Python archive, set `AGENT_TELEMETRY_PYTHON_ARCHIVE` to its path. `AGENT_TELEMETRY_SDK_PATH` can select another installed SDK. The disk image contains an `Applications` shortcut for drag-to-install. The published DMGs use this script on matching architectures and remain unnotarized.

The bundled interpreter comes from Astral's `python-build-standalone` release `20261026` (CPython 3.15.2, which includes `compression.zstd` for Codex's compressed rollouts). The package script pins separate Apple Silicon and Intel archive hashes in source. The archive is an install-only, stripped runtime; the app removes its unused `pip`, `idle`, and `pydoc` launchers and includes CPython's license file and a `BUILD-INFO.txt` with the source and checksum. The Python backend uses no third-party packages.

## Signed distribution

Set `AGENT_TELEMETRY_SIGN_IDENTITY` to a Developer ID Application signing identity. For notarization, first store credentials in the macOS Keychain with `xcrun notarytool store-credentials`, then set `AGENT_TELEMETRY_NOTARY_PROFILE` to that profile name before running the package script. The script signs nested Mach-O files before the app, submits the DMG, waits for notarization, and staples the result. Do not put signing passwords, API keys, or certificates in the repository.

Build and notarize each architecture on a matching Mac. The current package script emits architecture-specific images rather than a universal binary.

## Data and privacy

- The app reads the same supported local coding-tool logs as the dashboard; source logs stay where the tools wrote them.
- The Python service binds only to `127.0.0.1` and writes its durable cache in Application Support.
- It attaches to an existing port-7878 dashboard without taking ownership. Quit/Stop leaves that service running. A custom dashboard port is not supported by this client.
- Control/heartbeat files are in `~/Library/Application Support/AgentTelemetryNative`, separately from the ledger, so they do not prevent importing into an empty data folder.
- The menu bar can show either a status icon or today's compact token and estimated-spend figures. The popover shows the labeled totals and monitoring state.
- Automatic monitoring and Open at Login are off by default. The dashboard's device-sharing feature stays off unless the user enables it there.
- **Import existing data…** copies `.usage_cache.json` and optional device-sharing state from a selected folder. It validates the JSON structure, stages a private copy, and leaves the source files untouched. Import is disabled while the local service is running and never overwrites data already in the app's support folder.
- The app bundle is built from an explicit source/assets allowlist. The packaging script also refuses to continue if it finds a user cache, peer state, or `server.log` in the resources it is about to ship.
- Failed refreshes keep the last successful summary, visibly mark it stale and retry; a late startup result cannot undo Stop. Menu figures render the incoming published value. Polling changes and owned restarts preserve dashboard filters and tab.
- Stop/Quit waits for an owned backend to finish parsing and save the ledger; it does not force-kill a long parse after a fixed deadline.
- Changing cadence during an outage keeps retrying. The closing app continues its heartbeat until saving completes, preventing a competing web launch.

## Local development

Run the web dashboard with `python3 dashboard.py` from the repository root for the existing standalone workflow. Build the native shell with `swift build --package-path macos/AgentTelemetryMac`. To create a DMG, use the package script above. The menu-bar app chooses icon or numbers in **Details & settings**. Refresh is shared with the web dashboard: 15 seconds by default, 1/5/15 minutes, or Manual. Changing it in either app updates the other. A manual refresh signals all clients within about a second plus request time; figures come from one snapshot. Native totals represent unfiltered Today, including connected devices. Cadence changes never restart the backend or reload its WebView; the embedded dashboard pauses polling while hidden. Log parsing retains the backend's separate `--interval` (20s by default). Older attached backends retain independent polling until upgraded and restarted.

Run `python3 tests/run_mac_native.py` from the repo root for isolated native display,
failure/recovery, cancellation and navigation regression checks. Run the stdlib suite
and frontend checks too. Signing traversal uses NUL-delimited names and signs every
nested Mach-O file before the container; Developer ID/notarization needs real credentials
and is not proven by an ad-hoc local package.
