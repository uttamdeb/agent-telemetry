# Local server controls, account snapshots and native activity

Features that act on this machine or read account data, and the guards each one keeps.

## Local server controls

`local_servers.py` owns the private `.local_servers.json` inventory beside
`--data-dir`; `local_servers_windows.py` implements Win32 listener discovery and
identity-checked control. macOS and Windows support lifecycle actions; Linux
returns `supported:false`. Windows asks for a working folder (never read foreign
process memory), starts commands in a job assigned before resuming, and validates
Stop against ownership and creation time on one held handle. Its immediate Stop
behavior must be disclosed before confirmation. The Windows tray opens the shared
web controls; macOS also shows pinned controls inline. Both macOS UI surfaces use the
Python API; do not reintroduce a separate native scanner/writer when the backend is
unavailable. Saved commands never belong in the ledger, health, summary or peer exports.
All endpoints are loopback-only; writes use `_csrf_ok()`. Start/Stop/Restart require
`confirmed:true`, and Restart also supplies the confirmed `serverId`. Keep process
identity checks, per-profile lifecycle serialization, inventory thread/file locks,
and failure preservation. No command inference, environment capture, auto-start,
force-kill on timeout or ledger rebuild. See docs/local-servers.md.

## Account snapshots

Cost's bottom subscription-limit card appears only for Codex/Claude sessions active
today on the local device. Tool/device selection applies; usage date/model/project
filters do not change account-wide quotas. Combine same-profile entries without
summing percentages, hide empty buckets and keep freshness/unverified-account labels.
Its meters use `GET /api/accounts`, separate from usage
data/summary and health. GET is offline. `POST /api/accounts` requires `_csrf_ok()`
and explicit `confirmed:true` consent for a one-time CLI lookup that may contact the
provider. Never start/resume a thread or model turn, login/logout, or redeem credits.
Codex uses only initialize, account/read (refreshToken:false), and account/rateLimits/read;
Claude uses auth status. Read accounts before/after Codex quota lookup and discard
changed accounts. Credential contents are never decoded; only file signatures and
non-reversible environment fingerprints detect changes. Other processes' credentials
remain unknown. A pipe reader owns closing stdout; closing it on another thread can
hang on an inherited pipe's read lock with recent Codex CLI builds.

`account_metadata` is private optional aggregate metadata in cache version 57.
Codex creator ids mean thread creator, never per-request payer. Claude accountUuid
values are incomplete observed record identities, never inferred auth/plan. Quota
snapshots are account-wide, timestamped and never summed across sessions/devices or
derived from tokens. Log quotas and Claude captures cannot be matched to current
sign-in. They stay explicitly unbound. Missing fields are unavailable; observations
older than five minutes, future-dated observations, passed/missing resets and failed
lookups are stale. Never refill a percentage just because the reset time passed.
Account metadata is excluded from peer exports and remote session displays.
After a failed lookup, reconcile the web view with an offline GET: the backend may
have discarded a switched account. Hide unverified previous identity/live limits
if reconciliation fails, and keep retry controls. Resolve log profile components
across both path separators so copied Windows ledgers stay distinct on macOS.

Versions 53–56 keep all entries during migration. Only available Claude/Codex logs
missing the private metadata marker reparse transactionally; archives stay unchanged
and a failed backfill retries. Peers 52–56 remain readable. Do not rebuild. Live
account results are memory-only. Optional `accounts.py --capture-claude` stores only
Claude's documented five_hour/seven_day status-line fields in AgentTelemetryNative,
outside the ledger; missing fields replace older captures. Claude's settings change only
through the confirmed **Connect Claude's status line** / **Disconnect** (`accounts.change_statusline`,
loopback-only `/api/claude-statusline`, signature-checked); never edit them any other way.
The script it installs is `STATUSLINE_SOURCE` in accounts.py, rewritten on app updates;
tests/test_claude_statusline.py runs it through /bin/sh, and on Windows CI through Git Bash
and PowerShell. See docs/account-limits.md for verified sources and limitations.
Each window carries `forecast` ({since, runs_out_at}, or None) from `accounts.forecast()`,
computed per request in `_present()` from the reading alone: no history is stored and the
ledger is unchanged. The dashboard renders it in `quotaForecastHTML()`; see
docs/account-limits.md → Run-out forecast for the rule and when it stays quiet.
Use tests/preview_accounts.py for web checks with mock data only (its Codex 5-hour window
and Claude week run out before their resets; the others last). Its Claude settings file is
in the temporary folder, so Connect/Disconnect can be tried safely; `--no-claude-limits`
starts before any Claude reading.

`native_activity.py` projects at most three newest local sessions active in the
last 15 minutes for `GET /api/native-activity`. It reads only retained aggregates
under `_refresh_lock`, applies `_one_per_conversation`, and never scans logs,
refreshes the ledger, or adds a cache field. The endpoint is loopback- and
origin-guarded; health, summary and peer exports do not include its rows. Each
`last_activity_at` is a source session end time, while `tokens` is that session's
lifetime recorded input + output + cache-read + cache-write total. It is not a
current-context or 15-minute token count. Missing or invalid counts remain
unavailable (`null`); inclusive Copilot SDK child breakdowns are not separate
rows. Titles are bounded and read only from the parser's retained session-title
field, which may be a short prompt-derived display title; raw messages are never
read or returned. The key is an opaque hash of the source identity and normalized
source path, never the displayed short id. `provider` is a tool-vendor label for
Claude, Codex, Copilot, and Cursor, not a billed-model provider; it is null for
tools with multiple model providers. The Windows and macOS clients use the
existing guarded `GET /api/local-servers` for the separate local server list.
