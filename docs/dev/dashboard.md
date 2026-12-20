# The dashboard: endpoints, UI, update and gotchas

How the web dashboard is put together, what its URL carries, how it updates itself, and the traps found so far.

## Endpoints for native clients and release notes

`--data-dir PATH` moves `.usage_cache.json`, `.peers.json`, and `.peers/` into a writable
directory; omitting it keeps the checkout-local paths. Native local clients use `/api/health`
for readiness only and `/api/summary` for today's token count and estimated spend. Health
must never include analytics records or project names.

Release notes are separate from the usage ledger. `GET /api/release-notes` reads cached
metadata offline; same-origin loopback `POST /api/release-notes` handles the baseline,
display acknowledgement and explicit GitHub check. Never fetch on startup or polling.
The first open seeds the baseline, and a later version is acknowledged only after display.
See [docs/release-notes.md](../release-notes.md).

Replay 2026 reads `GET /api/replay` (facts only, no paths); making it asks GitHub which
project repositories are public (automatic, cached for a day; licenses are read from the
checkout, and only licensed projects are asked about). Its one write is loopback and
`_csrf_ok()`: `POST /api/replay/save`, which the native apps use because their web views
can't download a blob. See [docs/replay.md](../replay.md).

The GitHub star request: free app only, an inline card on the third day of use, asked once.
`dashboard.star_prompt()` sits behind loopback, `_csrf_ok()`
`POST /api/star-prompt {"action": "seen"|"done"}`; health, data and peer exports never carry it.
- "seen" adds today's date (at most three) to `star-prompt.json` in the native support folder,
  and answers `show: true` from the third date until "done". Either button sends "done".
- `STAR_PROMPT` is False at import and only `main()` sets it, so every free launcher (the
  script, the pip CLI, the Mac app, the Windows tray, the editor's backend) asks and Pro, which
  imports the module without `main()`, never does. A state it can't save means not asking.
- The page asks once a day (`checkStarPrompt` after each successful load). The card is
  `#starPrompt` at the top of `#views`, outside every view so the empty-period markup swap
  can't drop it, and shown only on Overview (`syncStarPrompt`, called from `setView`).
- "Star on GitHub" is a plain `target="_blank"` link: the Mac web view opens it in the browser.
  The hosted Pro dashboard's bridge refuses the POST, so it never shows there either.

Connect Claude's status line (Cost → limits card) is the one place AgentTelemetry edits
another tool's settings. `GET /api/claude-statusline` (loopback only) gives the settings path,
the current and planned commands and a hash of the file; `POST /api/claude-statusline
{"action": "connect"|"disconnect", "signature", "confirmed": true}` is loopback, `_csrf_ok()`
and refuses a file that changed since that GET. `/api/accounts` adds `claude_statusline:
{state, error}` (no paths or commands) only for this machine. The hosted Pro bridge answers
`/api/accounts` with no entries, so the card and its button never show there. Details:
[docs/account-limits.md](../account-limits.md#connect-claudes-status-line-one-click).

## Tabs, the URL, the controls and extensions

Eight tabs in the sidebar: Overview · Cost · Models · Tools · Projects · Sessions ·
Local servers · Storage. Tab lives in `location.hash`. **Every filter lives in the query
string too**, so a reload, bookmark or pasted link opens the same view: `filtersFromURL()`
reads it at boot and `filtersToURL()` writes it after every `renderAll()`, both in `core.js`.
The params are `?range=` (a preset, or `custom` with `&from=&to=` as YYYY-MM-DD),
`?metric=` (`tokens|cost|messages|time`), `?rate=out`, `?tools=`, `?providers=`, `?models=`,
`?projects=`, `?ides=`, `?devices=` (each repeated once per value), `?exact=1` and `?q=`.
The Sessions-only `?session_type=subagents|other` selector filters that list after
the shared slice; it must not alter analytics totals. Unmarked rows are Other
sessions, not confirmed primary sessions. Preserve ID search, accessible full
Subagent labels, and the selector's reset on project/comparison drilldowns. Counts
follow the current range, shared filters and search. Delegation counts and Claude
sidechain tokens are whole-session evidence, not parent-child links; sidechain
tokens are already included in the parent's total. See docs/subagent-sessions.md.
Copilot SDK's inline child breakdowns are presented separately in payload
`session_children`. Combine them only in the Sessions list, after the same shared
filters/date scope. Never add them to `slice().sessions`, analytics records or project
counts: their usage is already included in the parent.
Keep full parent/agent identities, explicit parent links, unavailable usage labels
and recorded activity dates; do not infer activity on idle days or rename these children.
Only what differs from the default is written, params that aren't the filters' own are left
alone, and a change replaces the history entry the way switching tab does. `?theme=` and
`?side=collapsed|open` preset the look (handy for headless screenshots). **A new filter goes
in `S` and in both functions**, or it silently resets on reload; sort order, table twins,
muted series and expanded rows are display state and stay out of the URL. The sidebar
collapses to an icon rail (`[`, remembered as `aiu.side`); below 900px it becomes a top bar
instead.

**The controls are a sentence**, not a toolbar: "**Tokens** from **all tools** over **the last
30 days** ‹ ›". Each bold phrase is a `.dd` that opens its menu (`#metricPanel`,
`#filtersPanel`, `#rangePanel`); `periodPhrase()` supplies the connecting word ("over",
"in", "across", or none for "today" / "this month"); ‹ › (`stepPeriod`, keys `,` `.`) move
the window back or forward by its own length as a custom range, stopping at today. Tokens
are the default measure — the Overview hero follows it, with estimated spend below and
tokens excluding cache reads in the total's hover/focus tooltip (Escape dismisses it).
Messages/Time keep spend in
a tile; Cost uses the hero itself. Activity and Monthly rhythm keep their historical windows and
apply the same precision/dimension selection as `slice()` via `filteredRecords()`.
Every chart has a table twin (`.tv[data-tv]`, `chartTable()`); SVG chart data lives in
`chartTables`, separately from Chart.js instances. Each view
leads with one hero figure — keep it that way rather than adding a second.

The device name at the top of the sidebar is `DEVICE` in `dashboard.py`: the OS's own name
for the machine (`scutil --get ComputerName` on macOS, `%COMPUTERNAME%`, `/etc/machine-info`
`PRETTY_HOSTNAME`), falling back to the bare hostname. It's in the payload as `device`.

Aggregates are keyed `records["date\tmodel"]`, `tools["date\tname"]`,
`hourly["date\thour"]` — **every dimension carries a date** so the UI can filter by range.
In the payload every usage row (records, sessions, activity, tools, hourly, ctx, skills,
reads) also carries a `device` id; see [devices.md](devices.md).

**Optional extensions.** `core.js` exposes a feature-neutral registry: `EXT`,
`registerView({id, title, label, icon, after, html, render(d), badge(d)})` and
`registerSettingsPanel({html, begin, current, close, load})` and
`registerBackupSection({id, html, load(el)})`, a part of Settings → Backups after the local
list (Pro's cloud copies; `maintenance.js` renders it, calls `load` on each render and
Refresh, and logs one that throws without breaking the local backups). A plain `<script src>`
placed between `core.js` and `views.js` may call them; nothing in this repository does,
so the lists are empty and every loop over them is a no-op. `registerView` builds the
`#tabs` button and `#v-<id>` section, ignores an id that already exists, and `views.js`
merges registered titles into `VIEW_TITLES` (an unregistered `#hash` falls back to
Overview), dispatches `render(d)` inside `renderAll()`'s error guard and refreshes badges.
`tests/test_extensions_frontend.js` covers it. Extensions use the shared globals
(`RAW`, `slice()`, `fmt*`, `passSrc()`…) at call time, so renaming one is a contract change.

### Model maker marks

A model's name shows its maker's mark before the name: the Overview's Model mix, the Models
tables, legends and cards, the Cost bars, the filter lists and the Sessions model column.
`modelMaker()` in `core.js` takes the maker from the backend's `model_vendor` for Anthropic,
OpenAI, Google and Meta, and matches a model the backend files under "Other" by its family
(`OTHER_MAKERS`: MAI is Microsoft, GLM is Z.ai, Kimi is Moonshot AI, Composer is Cursor,
Hermes is Nous Research, and so on). An unmatched model gets no mark; tables, bar lists and
filter lists keep the mark's room so names line up ("Other" does too). A model or provider
name has no colour swatch beside it in lists, tables, cards and filters: the mark and the
name identify it. Colour stays where it identifies a chart mark: the bars, lines and areas
themselves, and the legends of charts that draw several models or providers. The tool keeps
its own mark. The marks live in `static/tool-icons/` with their sources; a new mark goes in
every package list (`pyproject.toml`, `MANIFEST.in`, `vscode/scripts/backend-files.js`,
`tests/check_python_distribution.py`), which `tests/test_frontend.js` checks.

## Testing a UI change

**Test a UI change** → headless Chrome catches render failures; both uncaught and caught
errors land on `document.documentElement.dataset.jsError`:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new \
  --virtual-time-budget=9000 --dump-dom "http://127.0.0.1:7878/#cost" | grep data-js-error
```

Sweep every tab at `?range=today` too: a line chart needs **two** points to draw a segment,
so single-day ranges render as empty axes unless the dataset uses `pointRadius: soloPoint(data)`.
Add `--screenshot=out.png --window-size=1560,2000` to eyeball it.

## Version and self-update

The sidebar footer shows the running version from this checkout's git metadata
(`VERSION` in `dashboard.py`: `git describe --tags`, commit, branch). Checking for updates
contacts the upstream only after the user clicks; there are no periodic update requests.
This is separate from opt-in device sharing and confirmed account lookups. `POST /api/update` (through
`_csrf_ok()`): `check` fetches the upstream and reports how far behind; `apply`
fast-forwards only — it refuses local edits to tracked files and commits the upstream
doesn't have — then saves the cache and re-execs the process (`_restart`), and the page
reloads once the new commit answers. A copy that isn't a git checkout shows no button.
The re-exec drops `--rebuild` (and any prefix argparse would accept for it) from the
arguments: it would delete the cache that was just saved, archived history included.

A packaged copy (no git) offers the release from the channel picked in Settings ›
Updates: Stable or Beta, saved per machine in `update-channel.json` beside the release-notes
state. `release_notes.py` owns it (`channel_choice`, `set_channel`, `_effective_channel`);
the rules, the default for a copy that never picked one, and why an older version is never
offered are in [docs/release-notes.md](../release-notes.md#update-channel). Betas are never
written into `release-notes.json`: older versions reject a file whose releases they can't
parse. A product whose channels are separate apps (AgentTelemetry Pro) puts a `channel_note`
string in its `/api/release-notes` answer; Settings › Updates then shows that note and no
switch.

**One-click updates for packaged copies** (`app_update.py`, the app halves in
`macos/.../SelfUpdate.swift` + `NativeControl.swift` and `windows/self_update.py` + `windows/tray.py`):
- A clicked check remembers what it offered (`_offer_from_check` → `UPDATER.offer(tag)`) and
  answers `install` (`supported`: a packaged copy with a release file for this OS and machine;
  `app`: an app that can install is running). The footer shows **Update to vX** only when both
  are true; otherwise the Download link as before.
- `POST /api/update {"action":"install"}` (nothing else in the body: the page never picks the
  release) starts a background download of the offered tag only. `GET /api/update` (loopback)
  is the progress: `state` idle | downloading | installing | failed, `progress`, a static `error`.
- The service reads the release from GitHub's API (published, not a draft, tag matches), takes
  the one asset named for this computer whose `browser_download_url` is the release's own
  address, and requires `SHA256SUMS.txt` and GitHub's `digest` (when given) to agree. When
  GitHub gives no digest, the `SHA256SUMS.txt` fallback is the check: the downloaded file's
  SHA-256 must still match it (and the size). When the API refuses for its rate limit
  (`fetch_release` raises `_Limited`), `release_from_downloads` builds the same two assets from
  the release's download addresses, with the size from a `Range: bytes=0-0` answer
  (`download_size`; a draft's files aren't served there, a 404 means no file for this computer);
  `release_file` and the checksum file then decide as usual, with no GitHub digest. The check's
  own fallback is in [docs/release-notes.md](../release-notes.md). The download follows redirects only within
  GitHub's download hosts, has no proxy, is bounded by the asset size and by 20 minutes in all
  (`DOWNLOAD_DEADLINE_SECONDS`; each read takes what one receive brings, `read1`, so a host
  dripping bytes cannot hold one read past it), and is kept in
  `<native support dir>/updates/` only when size and SHA-256 match. Earlier downloads there
  are removed; a verified file is reused.
- The hand-over is three files beside `native-control.json`, tied to the app's generation:
  `native-update-support.json` (the app at start, only when it can replace itself),
  `native-update.json` (the service's request: a unique `id`, path, sha256, tag) and
  `native-update-status.json` (the app's `installing`/`failed` report, which the page shows).
  A request no app takes within 30 s is withdrawn by id (a newer request is never removed) and
  reported. A taken request whose app never reports is failed after a grace period (app gone) or
  several silent minutes (app still running).
- **macOS:** the app checks the SHA-256 again, mounts the DMG read-only, and requires this
  app's bundle id, `AgentTelemetryBuildVersion` equal to the tag (or `<tag>-N-g<hash>` for
  rebuilt assets), `CFBundleShortVersionString` equal to its number, and
  `codesign --verify --deep --strict`. The `codesign` check is an integrity check only (the app
  is ad-hoc signed): it proves the bundle was not altered after signing, not who signed it. The
  SHA-256 from the verified release is what binds the file. The staged copy is checked again
  after the copy. It copies the app beside itself and a `/bin/sh` helper waits for the app to
  quit, swaps the bundles (the backup stays until the new app has opened; a failed move or open
  puts the old one back) and opens the new one, with `--resume-monitoring` when monitoring was
  on. If the helper gives up it leaves `native-update-result.json`, which the next start reports
  as failed. A translocated or read-only copy never offers it. As on Windows, a request while
  the dashboard on the port is not the one this app started (the editor extension's, say) is
  refused (`SelfUpdate.Failure.notOwned`): that dashboard would keep running, at its old
  version, under the new app.
- **Windows:** only an installer build (`BUILD-INFO.json`, bundled runtime) offers it. The
  tray checks the file name and SHA-256 again, starts the installer from the updates folder,
  detached, with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /RELAUNCH=1 /LOG=…`, then quits
  through its normal path. The installer waits for that quit (it never ends a process),
  upgrades in place and opens the app (`/RELAUNCH=1`); its log is
  `%LOCALAPPDATA%\AgentTelemetryNative\update-install.log`. Nothing runs from the
  installation folder while it is replaced. Monitoring that was on resumes after the relaunch:
  `resume_monitoring` in `tray-settings.json`, used once at the next start and cleared when the
  update fails. A tray still open seven minutes after starting the installer reports failed and
  allows a new attempt. A dashboard the tray adopted instead of starting is refused (it would keep running
  under Setup). A product with its own updater sets `Tray.ONE_CLICK_UPDATES = False` in
  its subclass.
- The page polls the progress, then `/api/data` until the offered version answers, and reloads
  only then. Versions compare the way the server reads them (`v` prefix, `-K-gHASH` and
  `-dirty` ignored), since the Mac app reports its tag and the Windows app its bare version. A
  failure the service reports shows its reason beside the release page link.
- The first update INTO a version with this feature is still manual.

`_upstream()` asks the remote (`ls-remote`) whether the branch's upstream still exists, and
falls back to the remote's default branch when it doesn't. A feature branch that was merged
and deleted keeps its local tracking ref, because a plain `fetch` never prunes. Comparing
against that stale ref reported "Up to date" forever, while `main` had moved on.

`load()` keeps a fetch failure ("cannot reach /api/data") apart from a render failure: the
second sets `data-js-error` — it used to be reported as the server being down, which hid a
render bug from the headless sweep.

## Gotchas

- **Never use the browser's `confirm()` / `alert()` / `prompt()`.** Every dialog is the
  app's own: `askConfirm({title, body, ok, danger})` in `core.js`, a styled `<dialog>`
  that resolves true only on the confirm button. `body` is HTML, so escape anything that
  came from data. `danger:true` paints the button `--bad` for anything destructive.
  Results and errors go inline (`.stg-msg`), never in a popup. While a dialog is open it
  owns the keyboard, and Esc closes it alone, not the drawer behind it.

- **A link from another site opens the page, nothing else.** `_origin_ok()` refuses a cross-site
  `Sec-Fetch-Site` on every GET, except a top-level page load of `/` or `/index.html`
  (`_link_to_page`: `navigate` + `document`), so the Pro portal's "Open local dashboard" works.
  Frames, scripts, fetches and every `/api/*` read stay refused; the Host check always applies.
- **A link is untrusted input.** Whatever `filtersFromURL()` reads may have been written by
  another page, and this app has write endpoints behind only a same-origin check, so script
  injected through a crafted `?projects=` would get past it. Dates, tool ids, `range`,
  `metric` and `rate` are validated on the way in (`renderPills` calls `SRC[s].label`, so an
  unknown tool id would also throw); project, model, IDE, provider and search text only ever
  reach the page through `esc()` or `.textContent`. Keep it so for any new param.
- The **PWA service worker is opt-in** (gear menu, `localStorage` `aiu.pwa`) and never
  registered without consent — a service worker controls the origin until unregistered,
  and localhost ports get reused by other tools. It is network-first: the cache is an
  offline fallback only, never preferred, or `git pull` wouldn't take effect until the
  second reload. `/api/` is never intercepted.
- **Durable ledger**: sessions pruned from disk stay counted and are marked `archived`, so
  totals never silently shrink.
- **`--rebuild` is genuinely destructive on a machine with archived history** — it is not
  just a Settings-panel-only hazard (see [ledger.md](ledger.md)). Forgetting this once already wiped 251
  archived Copilot sessions from the running cache mid-session; recovered from the same
  `~/ai-usage-archives/usage_cache_backup_*.json` that [ledger.md](ledger.md) tells you to make.
  Check `ls ~/ai-usage-archives/` (or wherever archives were made) BEFORE running
  `--rebuild`, every time — not just the first time.
- A `.dd-panel` that can overflow its `max-height` needs its most important action
  (here: the range picker's "Apply custom range") wrapped in `.dd-pin`, a
  `position:sticky` footer pulled into the panel's own padding — otherwise it silently
  requires scrolling to reach, which is how the custom date range historically hid its
  own submit button.
- Anything shown as a shell command must be built server-side from real discovered paths
  and `os.name` (`_cleanup_plan`) — never a hardcoded `~/Library/...` string.

## Desktop settings

The app switch uses the requested state. Only a matching heartbeat can show Running.
Keep the platform label and status together in `#nativeAppBox`, the anchor used by
downstream settings. The number input styles apply only to retention. The shared
interval belongs next to the desktop controls. Test starting, closing, uninstalled,
unsupported and failed launches without touching a real installed app.

Both native windows use the same drawer with `nativeApp=1`. Check it in
`native-glass` mode too. Its frosted background must keep chart labels behind the
drawer from competing with Settings when a WebView omits backdrop blur.
