# Sources: per-tool quirks and the IDE dimension

How each tool writes its logs, what the parser does about it, and how to add a tool.

## The IDE dimension

`records` carry an `ide` — which editor/surface the work ran in — resolved once per
aggregate by `_ide_of()` and filterable like project or model. Each source records it
differently and none agree on spelling, so they collapse to a shared vocabulary:
Copilot's comes from *which editor's storage* the file sat in, Claude/Codex stamp an
`entrypoint`/`originator`, and Cursor/Claude Desktop/OpenCode/Hermes run in exactly one
place. An unrecognised entrypoint passes through **as itself** rather than being forced
into a bucket, so a new host appears rather than silently becoming "VS Code".

**A new `entrypoint` value can collide in spelling with an unrelated `source`.**
`entrypoint: "claude-desktop"` on `source: "claude"` (Claude Code launched from
inside the Desktop app) and `source: "claude-desktop"` (Desktop's own agent-mode
logs — a different file format) both mean "the Claude Desktop app" to the user, but
the first fell through `IDE_FROM_ENTRY` unmapped and showed as a separate, oddly-cased
row. Mapped alongside `local-agent`, the older entrypoint for the same app.

**Claude Desktop has two modes, with separate data folders.** Signed in to Claude it uses
`Claude/` and stamps `claude-desktop`; set up with the user's own API key or provider it
uses `Claude-3p/` and stamps `claude-desktop-3p` (read from the app's own code, 19.39161.4,
2026-12-26). Both mean Claude Desktop, and `CLAUDE_DESKTOP_GLOBS` covers both folders. Code
tab transcripts go to `~/.claude/projects` in either mode, so only agent mode needs them.

**A label is also stored on each session row when its log is read**, while `records` work it
out on every payload. `ide_label()` runs over the stored and peer-sent ones too, so a new
entry in `IDE_FROM_ENTRY` reaches finished sessions without a reparse, and the two agree.

**Codex's VS Code variant is recovered from the editor, not the log.** Codex only ever
writes `vscode`, so Insiders work is indistinguishable from stable in the rollout itself.
But each editor's `globalStorage/state.vscdb` carries the Codex extension's per-thread UI
state under `openai.chatgpt`; a thread id appearing there means that editor opened it.
`_vscode_thread_owners()` builds {thread id → editor} across all known editors (60s TTL)
and `_ide_of` uses it. A thread present in TWO editors is genuinely ambiguous and is left
as plain "VS Code" rather than guessed — here that's 6 of 45.

**Still unrecoverable:** Claude Code. Its `Anthropic.claude-code` state holds only
settings and `hiddenSessionIds`, never a session list, and there is no per-editor
workspaceStorage for it — so `claude-vscode` stays "VS Code" whatever fork hosted it.
Same for any extension run inside Cursor/Windsurf/Antigravity that logs only "vscode".

Adding a VS Code fork is one entry in `COPILOT_ROOTS` + `EDITOR_LABEL`; the chat storage
format is identical across forks. Note newer builds nest sessions as
`chatSessions/<uuid>/index.json` instead of a flat file — both globs are needed.

## Per-source quirks

- **Codex has (at least) two incompatible rollout schemas.** Older/stable CLIs emit
  flat `event_msg` payloads (`agent_message`, `user_message`, `token_count`). Recent
  alpha builds (seen: `0.151.x`) wrap turn content in one `item_completed` event
  whose own `item.type` names the real kind (`UserMessage`, `AgentMessage`,
  `Reasoning`, `CommandExecution`, `SubAgentActivity`, ...) — `token_count` and the
  `response_item` tool-call events are unchanged across both, which is exactly why a
  schema mismatch here degrades quietly: tokens/cost/tools keep working while
  prompts/messages silently zero out. `parse_codex` handles both; if Codex ships a
  third shape, check `event_msg` payload types in a fresh rollout file before
  assuming the existing branches still apply.
- **Codex compresses idle rollouts.** In `sessions/**` and `archived_sessions/**` an idle
  thread's `rollout-<stamp>-<thread id>.jsonl` becomes the same name plus `.zst` (one
  zstd frame, no checksum: 180 files, 961 MiB packed / 1.8 GiB of text, the largest
  380 MiB, here). Both spellings are discovered (`CODEX_GLOBS`) and are ONE
  conversation. A compressed file is immutable, so `update_file()` hands it to
  `_update_codex_compressed()`: always read in full, keyed by size/mtime, never from a
  byte offset, streamed (`zstd_stream` / `_zstd_lines`, memory follows the longest
  record: the 380 MiB log peaks near 300 MiB where the plain path needed 1.3 GiB) and
  committed only after every frame decoded, so a failure leaves the previous entry
  (usually the rollout's archived plain one) as it was. `entry["size"]` is the bytes on
  disk, as Storage lists them. The same `_codex_stale()` markers force a full re-read.
  **Decoding has one seam, `_zstd_backend()`**: Python 3.14's `compression.zstd`, else the
  `zstd` command, else nothing (OpenClaw's `_zstd_decode_many` uses it too). The bundled
  macOS and Windows runtimes are CPython 3.15.2, which has `compression.zstd`, so the
  installed apps decode with no `zstd` command; a source checkout on Python 3.13 or older
  still needs the command. Without either, `update_file()` raises
  `ZstdUnavailable`; `_refresh_locked` counts it (`_meta` / payload
  `codex_compressed_unread`, one stderr line with no path whenever the count changes, the
  sidebar note, the Settings hint) and creates NO entry and NO log error: nothing in the
  ledger is dropped or zeroed, and the archived plain entries keep counting. A damaged
  or truncated file raises `ZstdReadError` through the normal parse-failure path
  (stderr, diagnostics "could not be parsed"), is not decoded again until its size or
  mtime changes (`_ZSTD_BAD`), and never commits a partial read. A zero-byte `.zst`
  (still being written) is skipped and never replaces an entry. Lines split on `\n`
  ONLY: the plain path's `str.splitlines()` also splits on U+2028/U+2029/U+0085, which
  Codex writes unescaped, and drops those records (one rollout here lost a prompt that
  way), so do not "fix" the compressed reader to match it. The session timeline reads
  the same stream, bounded at 64 MiB of decoded text; without a decoder it reports the
  log unavailable. Cleanup commands and "reclaimable" include `*.jsonl.zst` only where a
  decoder exists: never offer an unread log for deletion. Session ids, titles, IDE and
  subagent detection need no special case: `session_meta` is read the same way.
- **Codex usage comes from `token_usage_record` once a rollout has one.** Builds from
  2026-09 log one per model response (with a `response_id`), written before its
  `token_count` twin. `token_count` alone misses a compaction request (it logs zeros
  after `compacted`) and a response cut off mid-turn. Before the first record, and in
  older rollouts, `token_count` is used — but an event whose (`total_token_usage`,
  `last_token_usage`) pair was already seen in the last 32 is a re-emission, not new
  usage: Codex repeats the previous one when a turn starts, and two Codex processes on
  one thread interleave two running totals in the same file, so a repeat can land a few
  events late (776 had double-counted 116M tokens). To check the arithmetic, chain each
  event onto the counter it continues and compare to Codex's own totals — neither
  `threads.tokens_used` in `state_5.sqlite` (it resets, and omits compactions) nor a
  `guardian_review` rollout's total (forked from the session it reviews, it starts with
  that session's total on the clock) can be compared directly.
- **A forked Codex thread opens by replaying its parent.** `/fork` and every subagent
  (Codex forks subagents from the parent) write `session_meta.forked_from_id`, then rewrite
  the parent's whole history into the new file within ~0.2s: token_counts, replies,
  prompts, tool calls, even spawn markers. `parse_codex` skips that burst — it ends at the
  first gap over 1s (`state.replay_last`) — keeping only `turn_context` for the inherited
  model. One `/fork` here replayed 73 usage events, matching its parent's running total to
  the token. Don't use a fixed window: real work resumed 3.5–4.8s after `session_meta` in
  every fork seen, so a fixed 5s cutoff would also clip the fork's own first turn.
- **Codex cache writes are carved out of input.** `cache_write_input_tokens` is a subset of
  `input_tokens`, disjoint from `cached_input_tokens` (in >= cached + written in all 35,736
  events checked), so it moves from `in` to `cc`/`cc5` and bills at the write rate.
- **Codex's Fast tier is in the thread settings, not the usage.** `/fast` (Codex's "Fast
  mode") sends `service_tier` "priority". The rollout records it only in `event_msg`
  `thread_settings_applied` (`thread_settings.service_tier`, "default" otherwise), written
  before each turn and again when the setting changes. No usage record, `token_count` or
  `turn_context` carries the tier. A change can land while the previous turn is still
  running (2026-12-09: /fast pressed, the running turn interrupted, "continue" sent), so
  `parse_codex` binds the tier to each turn at `task_started` and a `token_usage_record`
  looks up its own `turn_id`. Fast turns' usage, replies and tool calls go to
  "<model> (fast)" rows, and the timeline marks "Turn started · fast mode". A log with no
  settings event (older CLI builds) stays on the standard row. "ultrafast" and "flex" are not
  modeled yet and stay standard.
  - **A thread's first settings event describes the turn already running.** Codex 0.164 and
    later write it with the first turn's context, just after `task_started` (Codex's
    `session/mod.rs` appends both together; the few subagents here that wrote it earlier had it
    before `task_started`). Older builds wrote none until something changed, always after a
    response here. So until a response is counted, it is bound to the turn that is
    running. Found 2026-12-22, when a subagent on Fast showed as standard: 56 requests
    at half their cost.
  - **A fork writes its own settings event inside the history it copies**, before its first
    `task_started`; the replay guard skips both. An event there that names the fork's own
    thread id is read all the same.
  - A message sent into a running turn does not change that turn's speed (`apply_steered`:
    "the active turn keeps its existing context"). Codex can also switch a running turn itself
    (`turn/settings/update`), but logs nothing, so that part of a turn cannot be told apart.
  - `codex_tier_version` marks an entry parsed with this rule (2 since the first-turn rule);
    older entries reparse once. Usage only moves between a model's two rows, so
    `CACHE_VERSION` stays as it is and devices on different versions keep sharing.
- **Codex's built-in tools are `response_item`s of their own type** —
  `web_search_call`, `tool_search_call`, `image_generation_call` — not function calls and
  never an `event_msg`. Web searches were uncounted until they were read from there.
  **From 2026-07 they are also, then only, completed items.** Builds up to July wrote each
  web search twice (a `web_search_call` and a `WebSearch` item, 1:1 every month, ids not
  always equal); later builds write only the item, first as `WebSearch`, then (from
  2026-08) as an `Extension` item with `kind` `web.search` (one per search, page open or
  find in page) or `image_gen.generation`. Reading only the response items lost every
  search after mid-July (about 2,200 here). `_codex_builtin()` counts the larger of the two
  logs per turn, so twinned builds still count once. Other `Extension` kinds
  (`clock.sleep`) are also logged as function calls and are counted there.
  `codex_tools_version` marks an entry parsed with this rule; older entries reparse once.
- **Codex's session title lives outside the rollout.** `~/.codex/session_index.jsonl`
  maps thread id → `thread_name`, and that is the name Codex's own UI shows. It is
  append-only, so a renamed thread gets a NEW line and the LAST one wins — same
  shape as Claude's `aiTitle`. Applied at rank "ai" so it beats a prompt snippet.
  ~80% coverage here; threads with no entry keep the first-prompt title. Do NOT
  reach for the editor's `agentSessions.model.cache` instead: it holds the same
  string but appears and vanishes within seconds while VS Code runs.
- **Codex subagents self-identify** via `session_meta.thread_source == "subagent"`
  in the CHILD's own file (plus `parent_thread_id`, `agent_path`, `agent_nickname`)
  — no cross-file correlation needed, unlike Claude Code. A subagent's task is
  usually never an in-band `UserMessage` in its own log (it arrives at spawn time),
  so `_finalize_session` falls back to the leaf of `agent_path` as its title, and
  only when no real prompt was ever found. The PARENT's own file separately counts
  `SubAgentActivity` "started" markers into `subagents` (a count, the same field
  Cursor uses) — read that, not `side` (which Codex never sets: its subagents are
  wholly separate sessions, not sidechain records mixed into the parent's stream).
- **Cursor** (`state.vscdb`): `cursor_data.py` reads bounded, read-only snapshots of
  `composerHeaders`, `composerData:*` and `bubbleId:*`. Explicit workspace mappings
  come from sibling `workspaceStorage` metadata; cwd remains private. Preserve full
  composer IDs, per-message dates, safe tool labels/status, explicit parent links and
  recorded usage only. Current model/context settings are separate from historical
  response/model/token attribution. Zero token placeholders mean unavailable, not
  free usage. `agentKv` enrichment requires unambiguous request/tool-call IDs; no
  arbitrary row-order inheritance, text-length estimates, context-meter billing or
  DB-mtime activity dates. Unknown binary detail stays unavailable. Timeline output
  is whitelisted, bounded and resolved from the full ledger identity/discovered DB.
  Private hashed bubble summaries preserve telemetry after source tombstones;
  restored rows replace their original contribution. Undated receipts remain
  whole-session supplements outside dated totals. Cache 63 retains v53–62 ledgers
  and v52–62 peers; do not rebuild.
  Cursor peer exports use explicit safe allowlists and opaque store keys, never
  workspace paths, raw events, request joins, blobs or source content. See
  docs/cursor.md and docs/cursor-codeburn-comparison.md. Metadata-only activity
  remains visible separately from Overview's token/cost shares.
- **Copilot** logs real `promptTokens`/`completionTokens` on finished requests in current
  VS Code builds; older chats have none, so their tokens are estimated from message text
  (chars/4). It also logs a premium-request multiplier in `result.details` ("… • 1x") —
  that's a separate billing unit, never USD. SDK/CLI/Agent Host sessions use
  `~/.copilot/session-state/*/events.jsonl`. `_copilot_sdk_hosts()` indexes canonical
  UUID directories at `<editor>/agentSessionData/*/session.db`; join
  `session_metadata.defaultChatProviderData.sdkSessionId` to the SDK id, then
  `turns.event_id` to the SDK user event and `turn_usage.turn_id` to `turns.id`.
  Prefer `_meta.turnTokenTotals` (inclusive of subagents); top-level usage is only
  the last call, never a whole multi-call turn. Do not add direct/subagent totals
  or contextAttribution sizes on top. Only main-agent messages count as replies;
  tool request/execution twins and replayed event IDs count once. Exact-only keeps
  covered-turn activity separate from missing-turn activity. SDK usage is never
  estimated from text. Read-only DB snapshots track WAL changes even without an
  appended SDK event. Preserve recovered numeric-only turn snapshots if the
  auxiliary DB disappears. Malformed records leave the old aggregate retryable.
  `assistant.usage` is normally ephemeral; persisted copies are usable. Cumulative
  snapshots must never be summed with persisted `session.usage_record`
  receipts. SDK parser revision 2 deduplicates per-call receipts and live twins,
  uses complete dated receipts only when they cover host totals, and re-anchors
  stale origin ids from explicit user/assistant turn ids (reset on reused counters).
  Compaction `threshold` / context-limit / memory-pressure / model-switch triggers
  retain their meaning; completion tokens count once, including between turns.
  Available SDK logs reparse on revision changes; archived entries stay untouched.
  Shutdown totals are cumulative, not additional calls. Multi-day shutdown totals have no
  per-day attribution and stay supplemental metadata. No SDK attachment/resume,
  model request, credential read or automatic OTel setting change. Source ids and
  palette stay `copilot`; unavailable/partial/error sessions carry a tooltip.
  Cache **58** adds optional SDK coverage metadata and retains all v53–57 entries;
  peers 52–57 remain readable. Cache 61 retains all v53–60 entries and peers 52–60.
  SDK revision 3 backfills the private parent cwd and named, explicit agent IDs.
  SDK revision 4 labels sessions the terminal CLI started (`workspace.yaml`
  `client_name: github/cli`) "Copilot CLI"; other unhosted sessions stay "Copilot SDK".
  Copilot child receipts/compactions are inclusive breakdowns, not extra summary usage.
  Agent desk projects these as linked child rows and marks unavailable/partial usage.
  Parent and child compaction timing is isolated by agent ID. Never rebuild.
  See docs/copilot-sdk.md.
  Still not read: JetBrains and `GitHub.copilot-chat/transcripts/` (turns only).
- **OpenCode**: current versions use one SQLite `opencode.db`; older ones use
  `storage/message/<session>/msg_*.json`. All are read. The DB parser supports both
  `session/message/part` (V1) and `session_v2/session_message` (V2). V2's message role
  is a column; model identity is `data.model`, and tools are in assistant `content`.
  Prefer the V2 copy of migrated sessions; keep V1-only sessions and V1 history for
  empty V2 migration stubs. V2 rows are ordered by session/time/sequence. Fork-copied
  rows preceding the fork session's creation are excluded, matching OpenCode's own
  stats even when its parent is gone. Idle/system/synthetic rows are not user prompts.
  Bad V2 JSON fails the parse so the previous ledger survives and retries. Only the DB records a real
  per-message cost, so cost routing keys on whether the aggregate's path ends `.db`.
  That cost is whatever OpenCode's model catalog says: a model missing from its catalog
  (Meta's `muse-ember-1.1` on release day) needs an entry under `provider.<id>.models` in
  `opencode.jsonc`, and without a `cost` there OpenCode logs $0. Model ids such as
  `muse-spark-1.3` reach `_canonicalize` through `_normalize_opencode`'s fallback.
  From OpenCode 1.3.16 (anomalyco/opencode#21047) `tokens.output` is the visible reply
  only and `tokens.reasoning` sits beside it (OpenCode bills both at the output rate);
  before that, output included reasoning. `_opencode_fold` adds reasoning into `out` for a
  session created under 1.3.16 or later (a V2 session with no version counts as new), and
  for any message whose reasoning exceeds its output, which proves it logged them apart. A
  session's `version` is the one it was created under, so an older session resumed under a
  newer OpenCode is folded only where that proof exists. `reason` stays a subset of `out`.
  The JSON store predates the change and is read as logged. `_OPENCODE_DB_REVISION`
  re-reads an unchanged `opencode.db` when the counting changes (3 also gives sessions
  their `reason`). Usage the ledger retains from before revision 2 (messages or sessions
  OpenCode deleted) is folded once by `_reconcile_store`, using the kept per-message
  summaries, and a retained session gets back its `reason` total from them. The summaries
  don't say which table a message came from, so that refold treats a message with no
  version as V2 whenever the store has V2 tables; a V1-only session with no version in a
  mixed store may over-fold there. A retained session kept before summaries existed stays
  as counted, and so does usage an entry read under revision 2 retained (beta only,
  between #128 and its follow-up).
- **Gemini CLI** is deliberately not parsed — its `chats/*.jsonl` hold only session
  bookkeeping, no prompts/tokens/model.
- **OpenClaw** (`$OPENCLAW_STATE_DIR`, default `~/.openclaw`; the former names `~/.clawdbot`
  and `~/.moltbot` too): one aggregate per AGENT directory, `agents/<id>/`, fully reparsed
  when its signature (DB, `-wal`, every transcript) changes. Current builds keep every session
  in `agent/openclaw-agent.sqlite` — `transcript_events(session_id, seq, event_json,
  event_zstd, ...)`, titles from `session_nodes.label` / `display_name`, the model from
  `session_windows`. Events of 1 KB or more are stored zstd-compressed with `event_json`
  NULL; `_zstd_decode_many` uses Python 3.14's `compression.zstd` or one batched run of the
  `zstd` command, and what can't be decoded is COUNTED and shown ("N OpenClaw events
  unread"), never estimated. Older builds wrote `sessions/<sessionId>.jsonl` (plus the
  `.jsonl.deleted.<ts>` archives the SQLite migration leaves behind) — read only for a
  session id the database doesn't have, or a migrated install counts twice.
  Event shape either way: a `session` header (`cwd`), then `message` entries; an assistant
  message's `usage` is `{input, output, cacheRead, cacheWrite, cacheWrite1h?, reasoning?,
  cost.total}` where `input` EXCLUDES cache reads and writes (OpenClaw's model layer
  subtracts them from the provider's prompt count) and `reasoning` is a subset of `output`.
  A fork copies its parent's messages, so a response is counted once per agent, keyed by
  (message timestamp, model, token counts) — and the check runs before any day/start
  bookkeeping, or the copy gives the fork its parent's start date. `usage.cost.total` is
  OpenClaw's own estimate: `_cost()` uses it only for a model with no `PRICING` row.
- **Hermes Agent** (`~/.hermes/state.db`, `$HERMES_HOME`, or `%LOCALAPPDATA%\hermes`): one
  SQLite store for all sessions. Unlike Cursor it logs a real per-model in/out/cache/
  reasoning breakdown in `session_model_usage` (hence `exact:true`), one row per model a
  session actually used — sessions can switch model mid-way, like Codex. `messages.tool_calls`
  is an OpenAI-shaped JSON array, read only for per-day tool and turn counts; message
  `content` is never read.
- **Antigravity** reads only direct `*.db` files under the exact App, IDE and CLI
  `~/.gemini/antigravity/conversations`, `~/.gemini/antigravity-ide/conversations`,
  and `~/.gemini/antigravity-cli/conversations` roots. One database is one conversation;
  duplicate copies under those roots share a full UUID and are deduplicated per device by
  the fullest ledger entry. Duplicate usage statistics in the companion table are not
  added. `generation_idx` and `step_idx` are different identities and link only through
  the explicit packed step-index mapping. Unknown-model usage counts once as `Unknown`
  without invented pricing; reasoning remains a subset of output. The bounded reader
  returns whitelisted timestamps, event kinds, model/tool labels, safe statuses, and
  numeric usage, never prompts, arguments, raw blobs, or account data. Timeline detail
  resolves only the full ledger identity and a rediscovered source path. A recorded
  `subagent: true` plus an explicit immediate `parent_id` is required for a parent link;
  `root_id` alone is not enough. `intent_only` checkpoints remain checkpoint events,
  never compactions. Standalone legacy `.pb` files are unsupported and unknown schemas
  report a parse error. No hooks are installed and no provider is contacted. The public
  [hooks docs](https://www.antigravity.google/docs/hooks) describe a separate
  `transcriptPath` under `brain/`; it is outside this parser. See docs/antigravity.md.
- **SQLite stores**: always open via `_open_ro_sqlite()`. Neither flag is safe alone —
  `mode=ro` reads the `-wal` (so a *running* tool's newest sessions are visible) but must
  create a `-shm`, which fails on read-only media; `immutable=1` needs no `-shm` but ignores
  the `-wal` entirely. The helper tries the first, probes it with a query (connect is lazy),
  and falls back to the second.
- **Live SQLite refreshes must track the WAL too.** Cursor and Hermes use a signature
  of the database and its `-wal`, like OpenCode. A committed message can change only the
  WAL until the writer checkpoints; checking just the main DB leaves the dashboard stale.

## Adding a tool source

**Add a tool source** → `parser.py`: paths, emit from `discover()`, write `parse_<tool>()`,
route in `update_file()`. Then `SRC`/`ORDER` in `core.js`, a `--t-<source>` colour in
`app.css` (re-validate the palette), bump `CACHE_VERSION`, update README, this file, and the file table in AGENTS.md if you add a module.
