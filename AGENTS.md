# AGENTS.md

**AgentTelemetry** — a local, **stdlib-only** dashboard that reads the logs your AI coding tools already write
to this machine and shows tokens, estimated cost, and breakdowns by model / day / tool / project / hour.
Everything stays on this machine by default. Only an explicit user action reaches the network: sharing with
paired devices, a confirmed account lookup, a clicked update or release-notes check, opening Replay (it asks
GitHub which project repositories are public), or a saved server command the user starts. Nothing to install.

```bash
python3 dashboard.py            # http://127.0.0.1:7878
```
Flags: `--port`, `--host`, `--interval`, `--data-dir PATH`, `--rebuild` (destructive, see below). The first run
parses everything (~30–60s with big Codex logs), then refreshes incrementally. Before starting it, check whether
it is already up: `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7878/api/data`.

This file holds the rules and pointers only. The detail lives in `docs/dev/` (table at the end): read the matching
file before changing that area, and put what you learn there, not here.

## Rules

1. **Stdlib only, offline.** No runtime dependencies. Vendor any JS (Chart.js already is).
2. **Never commit `.usage_cache.json`**, `server.log`, `.peers.json` or `.peers/` — that's
   the user's own prompts, projects, costs and pairing codes. A fresh clone must start empty.
3. **Never hardcode a path.** Derive from `HOME` / `%APPDATA%` / `%LOCALAPPDATA%` /
   `$XDG_*`. Split path components with `_leaf()` (handles `/` and `\`) — logs written on
   one OS get read on another.
4. **Commits are authored by the repo owner alone.** Never add a `Co-authored-by:` trailer.
5. **Costs are estimates** at API list prices; subscription users pay nothing per token.
   Keep that framing. Verify any price against vendor docs — never guess.
6. **Attribute by tool, not by model.** A Claude model run inside Copilot counts as Copilot.
7. **Bump `CACHE_VERSION`** whenever an aggregate's shape changes.
8. **Never `except Exception: pass` around a parser.** A swallowed error is
   indistinguishable from "the user doesn't have this tool" — that's how a `TypeError`
   once made the whole OpenCode parser silently yield nothing. Write to stderr.
9. **Any write endpoint goes through `Handler._csrf_ok()`.** There's no auth, so any page
   the user visits can POST here; with `Content-Type: text/plain` it's a CORS simple
   request with no preflight. That was enough to set `cleanupPeriodDays=1` and make Claude
   Code delete transcripts. The guard demands a JSON content type and same-origin.
10. **Colours are a validated palette and `ORDER` in `core.js` is the safety mechanism** —
    adjacent pairs must clear CVD ΔE ≥ 8 and normal-vision ΔE ≥ 15 in *both* themes.
    Re-run the data-viz skill's `validate_palette.js` over the whole sequence after any
    reorder or hue change. Identity must never be colour-alone: keep legends and tooltips.
    Tool marks come from `SRC.icon`, not the billed model/provider. Use `toolIcon()` /
    `toolLabel()` for identity throughout filters, badges, bars, legends and tables;
    retain chart swatches and the existing series colors. Brand marks are local assets
    with documented sources; never fetch icons remotely at runtime. Icon-only references
    carry the full tool name/provider as an accessible label and tooltip. A model's or
    provider's name carries its maker's mark (`modelIcon()`, `modelMaker()`), never in place
    of the tool's, and no colour swatch outside chart legends; a model whose maker isn't
    known gets no mark.
    OpenCode's display name is `OpenCode`; its source id, paths and asset names
    remain `opencode` for compatibility with existing ledgers and saved filters.
11. **"AgentTelemetry Pulsar" is `parser.py`'s user-facing name, nothing more.** The brand
    appears only in user text and docs. Never rename the module or file: `dashboard.py`, the
    tests, the packaging allowlists and downstream builds import `parser` by name.

## Never lose the user's history

- `.usage_cache.json` is data, not cache: once a log is deleted, its usage exists only there (`archived`), and
  usage a tool removed from a live log is kept there too (`_retained`). Neither can be re-derived.
- Never run `--rebuild` (or the Settings Rebuild / Delete cache) as a migration: it drops archived and retained
  usage. Back the file up first (`~/ai-usage-archives/`) if a rebuild is truly needed.
- A `CACHE_VERSION` bump keeps archived entries and lists every older version as compatible. A parser fix that
  lowers counts must bump it, or retention keeps the old figures.
- Never add a way to clear the cache without the same warning. Details: [docs/dev/ledger.md](docs/dev/ledger.md).

## Traps that have bitten before

- Never use the browser's `confirm()` / `alert()` / `prompt()`; use `askConfirm()` and inline messages.
- Everything read from the URL is untrusted: validate ids, dates and enums, and show text only through `esc()` or
  `.textContent`. A new filter goes in `S`, `filtersFromURL()` and `filtersToURL()`, or it resets on reload.
- Every aggregate key carries a date (`records["date\tmodel"]`, …) and every payload row a `device` id.
- `/api/health` never includes analytics records or project names. Peer exports never carry `_retained`,
  `_store_detail`, `_parsed_under`, account metadata or setup data.
- Codex's program comes from `native.codex_executable()`, never a bare `shutil.which`.
- Never `os.kill` a pid on Windows (it terminates the process); use `OpenProcess`.
- A command shown to the user is built server-side from discovered paths and `os.name` (`_cleanup_plan`).
- Prices change on dates: [docs/dev/pricing.md](docs/dev/pricing.md) lists the scheduled moves into
  `PRICE_HISTORY`. Check them against today's date, and never encode a price before it takes effect.

## Checks

`python3 -m unittest discover -s tests`, `node tests/test_frontend.js` (and the other `tests/test_*_frontend.js`
harnesses), `swift build --package-path macos/AgentTelemetryMac`, `python3 tests/run_mac_native.py`; on Windows
`python windows/tray.py --self-test` and `python install.py --no-launch`. CI runs the backend and frontend checks
on Linux, macOS and Windows. For UI changes, sweep every tab in headless Chrome and look at the screenshots
([docs/dev/dashboard.md](docs/dev/dashboard.md)). Windows visual changes need the screenshot harness
([docs/dev/native-clients.md](docs/dev/native-clients.md)).

## Layout

| File | Role |
|---|---|
| `dashboard.py` | stdlib `http.server`. Serves `/`, `/static/*`, `/chart.js`, `/manifest.json`, `/sw.js`, `/api/{data,storage,refresh,settings,cache,update,release-notes,devices}`. Owns the cache, the aggregate merge, `_cost()` and the device sharing listener. |
| `parser.py` | **AgentTelemetry Pulsar**, the log-ingestion engine (the module stays `parser.py`). `discover()` lists log files; `update_file()` routes each to a `parse_*`. Holds `PRICING` and the model-name normalizers. |
| `cursor_data.py` | Bounded read-only Cursor metadata and conversation-event projection; no raw content retained. |
| `antigravity.py` | Read-only Antigravity SQLite conversation snapshot and bounded safe event reader; parser integration routes the same records to every client. |
| `static/core.js` | `SRC`/`ORDER`, state `S`, formatting, date ranges, filtering. |
| `static/tool-icons/` | Bundled tool and model-maker SVG marks, pinned sources and licenses. |
| `session_names.py` | Warning previews, private title backups and verified original-tool renames. |
| `accounts.py` | Private account observations, optional read-only CLI account queries and Claude status-line capture. |
| `replay.py` | Replay 2026's facts: project identity, token coverage, chapters, the automatic GitHub check for the open-source chapter, saving into Downloads. Drawing and export are in `static/replay*.js`. |
| `release_notes.py` | Private cached GitHub release metadata and one-time first-open acknowledgement state; network access is explicit. |
| `static/charts.js` | Chart.js theming, `mk()`/`hbar()`/`areaDS()`, calendar + heatmap SVG. |
| `static/views.js` | The eight views, controls, events, boot. |
| `native_activity.py` | Pure, bounded projection for native clients' recent local-session list. |
| `index.html` | Shell only: sidebar (device name, tabs, live/refresh/theme/settings), page header (period, range, metric, filters), card markup, an SVG icon sprite. |


## Where the details live

| Read | Before you touch |
|---|---|
| [docs/dev/ledger.md](docs/dev/ledger.md) | the cache, `CACHE_VERSION`, archives and retention, backups, the session timeline, diagnostics, project renames |
| [docs/dev/sources.md](docs/dev/sources.md) | a parser, a tool's log format, the IDE dimension, adding a tool |
| [docs/dev/field-conventions.md](docs/dev/field-conventions.md) | any token, prompt, request or cost count that looks wrong |
| [docs/dev/pricing.md](docs/dev/pricing.md) | `PRICING`, `PRICE_HISTORY`, a model at $0, what cannot be priced |
| [docs/dev/dashboard.md](docs/dev/dashboard.md) | the web UI, URL parameters, extensions, native-client endpoints, release notes, self-update, UI testing |
| [docs/dev/native-clients.md](docs/dev/native-clients.md) | the macOS and Windows clients, installing, title edits, packaging, release downloads |
| [docs/dev/analytics.md](docs/dev/analytics.md) | setup inventories, Activity categories, active time |
| [docs/dev/local-features.md](docs/dev/local-features.md) | local server controls, account snapshots, the native activity list |
| [docs/dev/devices.md](docs/dev/devices.md) | sharing with your other devices, peer exports |

Feature references sit beside them in `docs/` (`release-notes.md`, `cursor.md`, `copilot-sdk.md`, `antigravity.md`,
`recorded-effort.md`, `account-limits.md`, `local-servers.md`, `project-relocations.md`, `subagent-sessions.md`, `replay.md`, …).
