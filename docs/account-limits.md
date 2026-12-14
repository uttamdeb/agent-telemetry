# Account information and subscription limits

Research and implementation notes, verified 2026-10-12. The feature appears in the
bottom of web Cost, including the macOS embedded dashboard. Only Codex/Claude tools
with local session activity today appear; the card is hidden when neither is used.
Native tray/menu summaries
continue to show today's usage; this change does not add quota meters to those panels.

## Sources and evidence

| Source | Reliable fields | Limits of the evidence |
| --- | --- | --- |
| Codex rollout `session_meta` | `creator_account_id`, `creator_user_id` | Thread creator only. A resumed thread, fork or running process can use another account. Not per-request billing attribution. |
| Codex `event_msg/token_count.rate_limits` | `used_percent`, `window_minutes`, `resets_at`, optional bucket and plan | Account-wide observation at the event timestamp. The snapshot has no billing account ID. Recent local logs contained 300-minute and 10080-minute windows. |
| Codex app-server | `account/read` account type/email/plan; `account/rateLimits/read` bucket windows | Explicit one-time lookup via the CLI on the dashboard's PATH and its `CODEX_HOME`. Other processes/app profiles may use different auth. Missing fields remain unknown. |
| Claude transcript top-level `accountUuid` | Account IDs observed in records | Optional and historically incomplete. Does not establish auth, plan or per-request payer. Recent inspected transcripts contained no continuous percentage snapshots. |
| Claude `auth status` | Auth method, provider, optional email/org/plan | Explicit one-time CLI lookup, not retrospective session attribution. No quota percentages. CLI versions/provider setups may omit fields. |
| Claude status-line stdin | `rate_limits.five_hour` / `seven_day`: `used_percentage`, `resets_at` | Optional subscriber fields after an API response. No account identity; cannot bind a capture to the current sign-in. Gateway spend limits are a separate concept and are excluded. |

Primary references:

- [OpenAI Codex app-server auth endpoints](https://learn.chatgpt.com/docs/app-server#auth-endpoints)
- [Claude CLI reference](https://code.claude.com/docs/en/cli-reference)
- [Claude status-line reference](https://code.claude.com/docs/en/statusline)
- [Claude monitoring identity attributes](https://code.claude.com/docs/en/monitoring-usage)

The supplied Codex screenshot showed ChatGPT Plus with 89% remaining in both windows.
It is a visual reference, not a live data source. Tests use synthetic 11%-used snapshots
to reproduce those bars; no real account, transcript or screenshot is committed.

## Behavior and privacy

The default view reads only local, allowlisted observations. It does not read/decode
credential contents or scrape account websites. GET `/api/accounts` never runs a CLI
or contacts a provider. Each **Refresh account & limits** / **Refresh account** action
shows the local consent dialog and makes one guarded JSON POST with `confirmed:true`.
There is no background network polling or permanent opt-in. CLI reads never start,
resume or run a model turn, login, logout, buy credits, or redeem quota resets.

Codex reads account before and after the quota request on one app-server connection.
Account/file changes during the lookup discard the result. Later credential-file
signature changes hide its previous account identity and quotas until another lookup.
CLI environment overrides are checked only for the dashboard process. External host
tokens, keychains and environment changes in other already-running apps cannot be
observed reliably, so this feature cannot promise their effective billing identity.

Snapshots are never summed across sessions, buckets, profiles or devices, and never
inferred from token counts, context-window utilization or estimated API cost. Local
log observations and Claude captures are explicitly unbound to current sign-in.
Quota cards are independent of usage date/model/project filters, respect tool/device
selection, and are hidden when only remote devices are selected. Entries for the same
profile are combined without summing percentages; empty buckets are omitted. Available
account details, reset times and freshness remain visible. Local captures retain a
short account-unverified label. Distinct profiles stay separate, with their paths in
collapsed details only when disambiguation is needed. Private session metadata is absent for
peer sessions and excluded by the device export allowlist.

Five minutes is AgentTelemetry's freshness policy, not a provider guarantee. Every
snapshot shows its observation time and reset time. Older/future timestamps, failed
reads, missing reset times and passed resets are stale. A reset passing does not make
the meter 100% remaining: the last percentage is kept as a historical observation.
Absent or malformed fields show unavailable rather than zero usage. Account lookup
failure retains last successful values only while the local credential signature
matches, marks them stale, and allows a retry.
The web view reconciles a failed lookup with an offline local read. If that read
also fails, previous identities and live limits stay hidden until verified; retry
controls remain available. Windows-style log paths retain their profile grouping
when a copied ledger is read on macOS or Linux.

Credit balances, model-specific Claude weekly windows, exact remaining token/message
counts, plan pricing and historical per-request account attribution are not supported.
Subscription percentages do not establish how many requests remain or subscription
spend. Existing costs remain estimates at API list prices.

## Run-out forecast

Each window with a known percentage, reset time and length also gets one line:
"At the pace since 10:20 AM, it runs out around 1:22 PM", or "… it lasts until the
reset". `accounts.forecast()` computes it when the dashboard reads `/api/accounts`;
nothing is stored and the ledger doesn't change.

- **Window start** = reset time minus the window's length. Codex logs confirm it: a
  5-hour window read 0% used at 11:49:39 UTC with its reset at 16:49:31, and the
  reset stayed put while use climbed to 10% four minutes later. The weekly window
  works the same way. Claude's status-line capture gets the same forecast from its
  documented `five_hour` and `seven_day` windows; Claude's logs hold no percentages,
  so this rule is assumed for Claude, not observed in its data.
- **Pace** = the share used at the reading ÷ the time from the window start to the
  reading. The forecast continues that pace: run-out = start + elapsed × 100 ÷ used.
  Later than the reset, or nothing used yet, means it lasts until the reset.
- **When it stays quiet:** an unknown percentage, reset or length; a window already
  used up; a reading at or past its reset, or from the future; and the first part of
  a window (10 minutes, or a twentieth of the window if longer: 15 minutes of a
  5-hour window, about 8.4 hours of a week), when one percent moves the estimate too far.
- **A run-out before the reset** gets a warning mark. A projected time that has
  already passed reads "may already have run out": the reading is older than the
  pace it implies.

It is an average since the window began: a burst after a quiet start runs out sooner
than it says, and a reading taken just before a break overstates the pace, since the
break isn't in it yet. Stale readings keep
their forecast, computed from the reading's own time; the meter already says
"Stale snapshot". Claude captures carry the capture time, and an idle session can
re-emit an older percentage, which slows the apparent pace. Percentages are never
summed, and no forecast is made from tokens or cost.

## Optional Claude capture

Claude does not write its documented status-line percentage payload into every
transcript, so its limits reach AgentTelemetry only through its status line. Either
way below stores only the two subscriber windows in
`AgentTelemetryNative/claude-quota-snapshot.json`. The file is outside the durable
ledger, so it does not interfere with native ledger import. Missing windows replace
the previous capture. It stores no session paths, prompts, identity, credentials or
gateway spend data.

### Connect Claude's status line (one click)

When Claude Code was used today, the limits card on Cost offers **Connect Claude's
status line**. Only this machine's own dashboard sees it (`GET /api/claude-statusline`
and its POST are loopback-only and the POST goes through the CSRF guard). The dialog
shows the settings file, the status line you already have and the exact
`statusLine` value before anything changes; nothing changes until you confirm.

- **What it writes.** Only the `statusLine` key of Claude's user settings
  (`$CLAUDE_CONFIG_DIR/settings.json`, else `~/.claude/settings.json`). Other keys,
  their order and the file's indentation stay; a symlinked file stays a symlink.
  The file must be valid JSON (Claude's settings are strict JSON); otherwise the card
  says so and nothing is written. The POST carries a hash of the file as the dialog
  saw it, so a change made by Claude Code in between is refused, not overwritten.
- **What runs.** `claude-statusline.py`, written to the app folder beside the
  capture, run by the Python that runs the dashboard (the Mac app's own runtime, for
  example; a Homebrew-style versioned path is swapped for its `python3` name on
  PATH so upgrades don't break it). App updates rewrite the script, so it never
  depends on where AgentTelemetry is installed. It saves the two windows, then
  runs your previous status line with the same input and prints its output and
  exit code, or prints the remaining limits if you had none (nothing at all while
  there are none, so the status line stays blank as before).
- **Your previous status line** keeps its `padding`, `refreshInterval` and other
  fields and runs through a POSIX shell (`$SHELL` when it is bash/zsh/sh/dash/ksh,
  else `/bin/sh`), or on Windows through Git Bash when installed and PowerShell
  otherwise, as Claude Code does.
- **Windows.** Claude runs status lines through Git Bash or PowerShell, which need
  one unquoted forward-slash path. A folder name with a space takes its short 8.3
  name; when the drive has none, the card shows why it can't connect.
- **Disconnect** (in the card's *Claude status line* details) puts the previous
  status line back exactly, or removes the key, and deletes the script, its state
  and the saved readings. If someone else replaced the status line since, it is
  left alone and the card says so.
- **States:** connected, not connected, *broken* (the recorded Python is gone;
  **Reconnect** keeps your previous status line) and unreadable settings. When the
  last reading held no limits, the card says so with its time: an API-key sign-in
  never gets them (checked 2026-12-14: Claude Code 2.1.346 with an API key ran the
  status line after its reply and passed no `rate_limits`).

Claude Code documents status lines for its terminal CLI; JetBrains runs that CLI.
The VS Code chat panel is not documented to run them, so limits may not update from
there. Project or managed settings that set their own `statusLine` win over the user
file. `rate_limits` needs a Pro, Max or Ultra plan and Claude Code 2.1.80 or newer,
and appears after the session's first reply.

### Manual setup

`accounts.py --capture-claude` accepts the same JSON on stdin and emits a short quota
status line. To use it, set the command in your Claude user settings to your Python
executable followed by the absolute path to `accounts.py` and `--capture-claude`.
Resolve those paths from your own installation. For example, on a checkout where you
already invoke Python successfully:

```json
{
  "statusLine": {
    "type": "command",
    "command": "python \"/absolute/path/to/agent-telemetry/accounts.py\" --capture-claude"
  }
}
```

This example is a replacement status line. If you have an existing status-line script,
preserve it: pass a copy of its original JSON stdin to the capture command, discard
the capture command's stdout, and keep your existing display output. AgentTelemetry
edits Claude's settings only through the confirmed Connect and Disconnect above.
Claude reloads its settings itself; the next status-line update records a reading.

The capture is shared by local sessions; the latest completed capture wins, including
a payload with no quota fields. Its observation time is when the capture ran, not a
provider sample timestamp (the payload does not expose one). Idle sessions can emit
cached values. Captures therefore remain explicitly reported observations and carry
no identity even after a separate auth lookup. Pro/Max availability follows Claude's
documented payload; unsupported/API-key sessions show unavailable.

## Durable ledger and rollout

Cache version 57 adds optional private `account_metadata` and a backfill marker.
Versions 53–56 retain every ledger entry. Available Claude/Codex logs missing the
marker reparse transactionally; failure leaves the old entry/signature intact and
retries. Archived entries remain unchanged, with missing metadata shown as unknown.
Peers 52–56 remain readable. No rebuild is needed or performed. The account endpoint
is separate from `/api/data` and `/api/summary`; health remains free of identity and
analytics. Live account results are memory-only and disappear on backend restart.

Windows/macOS package allowlists include the new stdlib module without changing
published tags, dispatching builds, installing an update or publishing a release.
