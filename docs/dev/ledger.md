# The durable ledger, backups and history

Why `.usage_cache.json` is data, not cache, and everything that keeps it safe.

## The durable ledger is load-bearing — treat it as data, not cache

Once a log is deleted from disk its aggregates exist ONLY in `.usage_cache.json`,
marked `archived`. The Storage tab actively tells users deleting old logs is safe,
so that file stops being a cache and becomes the sole record. Two consequences:

- `load_cache()` **keeps `archived` entries across a `CACHE_VERSION` bump** while
  re-parsing live logs normally. They cannot be re-derived — the source is gone — so
  discarding them on a version change would silently destroy history the UI promised
  to keep. Newer fields are read with `.get()` defaults, so an old-shape archived
  entry degrades rather than breaks.
- Cache **59** adds optional Claude/Codex `reasoning_effort` metadata. Retain all
  v53–58 entries; peers v52–58 remain readable. Available supported logs lacking
  `reasoning_effort_version:1` reparse transactionally before the unchanged-file
  shortcut. Failed backfills retry; deleted archives remain unchanged. Never rebuild.
  Safe session metadata uses local-date/canonical-model buckets of recognized
  `levels` and `unrecorded` observations, with bounded response/context identity
  state kept private. It never changes model keys, prices, tokens, calls or time.
  Claude uses its own assistant `perTurnEffort` override or `effort`; null overrides
  fall back, malformed nonnull overrides remain unavailable. Inline sidechain usage
  stays unrecorded in the parent, while standalone children read their own fields.
  Codex uses recorded top-level turn-context effort matched to accepted usage;
  missing/invalid contexts clear earlier settings. Never infer historical effort
  from current config, thinking-token counts, spawn arguments or another session.
  Sessions labels and drawer details follow date/model/provider/device scope.
  See docs/recorded-effort.md for verified sources and limits.
- Versions 53/54 → **55** add optional Claude/Codex compaction metadata. Version **56**
  adds Haiku 5.5 request-tier pricing subsets. These migrations
  retain every existing entry; `update_file()` fully reparses available Claude/Codex logs
  missing `compactions`, replacing them only after success. OpenCode databases gain
  an `opencode_schema` marker and reparse once even on an unchanged signature to
  discover V2 history. Other sources continue
  incrementally and archived entries stay unchanged. A failed backfill retries even
  when the source size/mtime is unchanged. In v56, only available Claude logs with
  Haiku 5.5 usage missing `haiku_pricing` need a pricing backfill; other sources stay
  incremental. Peers with versions 52/53/54/55 remain readable.
- Cache **62** adds Antigravity while retaining every compatible v61 entry,
  including archives; peers with versions 52–61 remain readable. New
  conversations are discovered incrementally and do not need a rebuild. Its
  reverse-engineered SQLite reader preserves field-level recorded/partial/
  unavailable states, deduplicates generation/step rows only through their
  explicit packed-step mapping, and does not treat intent-only checkpoints as
  compactions. Standalone legacy `.pb` files remain unsupported. See
  docs/antigravity.md.
- Cache **64** adds discovery of Codex's zstd-compressed rollouts (`*.jsonl.zst`) and
  retains every v53–63 entry, live and archived; peers with versions 52–63 remain
  readable. No aggregate changes shape. It is bumped because a device that predates
  it counts a conversation's archived `.jsonl` entry and its live `.jsonl.zst` entry
  as two conversations, so an older receiver must refuse a newer export ("update
  both") rather than double count. The compressed entries appear beside the existing
  ones on the next normal restart: never rebuild, and keep the archived plain entries,
  which are the only record of a rollout whose compressed copy cannot be decoded here.
  See "Codex compresses idle rollouts" in [sources.md](sources.md).
- Cache **65** moves Codex turns on the Fast service tier to their own "<model> (fast)" rows,
  priced from `FAST_PRICING`. Every v53–64 entry is kept, live and archived, and peers on
  versions 52–64 remain readable. Available Codex logs without `codex_tier_version`
  (plain and compressed, through `_codex_stale()`) reparse once in full. If that fails, the
  caller keeps the old entry. Archived entries keep their standard rows: their source is
  gone. Totals do not change; usage only moves between rows. A v64 device refuses a v65
  export with "update both". Its `FAST_PRICING` has no OpenAI rows, so it would price these
  rows at $0. Never rebuild. See "Codex's Fast tier" in [sources.md](sources.md).
- Cache **66** adds Replay's per-day courtesy counts (`courtesy`: readable prompts, "please",
  "thank you") to Claude Code and Codex entries. Every v53–65 entry is kept, live and
  archived, and peers on versions 52–65 remain readable. Available logs without
  `courtesy_version` reparse once in full; the caller keeps the old entry if that fails.
  Archives keep no counts: their text is gone. Counts only, never text; peers receive the
  per-day numbers so a Replay covers every paired device. See [docs/replay.md](../replay.md).
- Cache **67** adds `unlogged` to Claude Code's main transcripts: per run, what its own
  running totals hold beyond the log. Every v53–66 entry is kept, live and archived, and
  peers on versions 52–66 remain readable. Available Claude logs without
  `claude_unlogged_version` reparse once in full; the caller keeps the old entry if that
  fails. Archived entries get no estimate: their log is gone. `records` and `sessions` still
  hold recorded usage only; the estimate is added to copies as they are read. A v66 device
  refuses a v67 export with "update both". Never rebuild. See "Requests Claude Code doesn't
  log" in [field-conventions.md](field-conventions.md).
- Cache **68** adds `model_calls` to Claude Code entries: the requests behind compactions,
  as recorded usage (`{request id: [timestamp, row model, usage]}`; its usage is in
  `records` too, and it is never exported). It also counts only the person's own messages as
  prompts, reads Codex's commands from what ran, and puts each Codex request on the model its
  record names. Every v53–67 entry is kept, live and archived, and peers on versions 52–67
  remain readable. Available Claude and Codex logs reparse once in full, because
  `claude_unlogged_version` and `codex_tools_version` are now 2; the caller keeps the old
  entry if that fails. Archived entries keep their old counts: their log is gone. It is
  bumped because prompt counts go down, which retention would otherwise undo. A v67 device
  refuses a v68 export with "update both". Never rebuild.
- **A reread must not need the file's size in memory.** Logs reach gigabytes, and a version
  marker makes every one of them be read from the start. `_read_new_bytes()` hands out lines
  one at a time. It used to hold the whole file several times over: 2,075 MB for a 348 MB log,
  so about 14 GB for a 2.4 GB one. That log now peaks at 770 MB.
- **`--rebuild` destroys archived sessions too**, not just the Settings buttons — it
  skips the cache entirely and re-parses from disk, and an archived session has no
  disk to parse. Back up `.usage_cache.json` before running it on a machine whose
  logs have been archived off.
- The Settings panel's **Rebuild / Delete cache** actions still drop archived
  sessions permanently; both warn about exactly this. Don't add a third path that
  clears the cache without the same warning.
- **One conversation can hold two ledger entries**, and each used to count in full:
  Codex's archive feature moves a rollout into `archived_sessions/` (the old path stays,
  archived, beside the new live one); Codex also replaces an idle rollout with
  `<rollout>.jsonl.zst` (the plain path goes missing and is archived beside the new live
  compressed one, and the reverse when a thread is decompressed to resume); and a
  Copilot chat can exist as both `<uuid>.json`
  and `<uuid>.jsonl` across its storage-format migration, or in both VS Code's and
  Cursor's storage after Cursor imported VS Code's. `build_payload` keeps one per
  conversation **per device** (`_one_per_conversation`: fullest including cache writes,
  then live, then newest). Use `_leaf()` on paths so Windows copies deduplicate on a Mac
  too; Codex's key is `_codex_leaf()`, the file name without a `.zst` suffix.
  A path found on disk is never archived: `_refresh_locked` clears the mark, which is
  otherwise only ever set when a path goes missing, so a log that came back (a rollout
  Codex decompressed) stayed archived and lost its timeline, rename and live views.
- **Usage a tool deletes from a log that still exists is kept too** (`parser.reconcile`,
  called from both `update_file` call sites in `dashboard.py`). Archiving only covers a
  path that disappears. OpenCode's database, Hermes and OpenClaw hold many sessions in
  one store, and a deleted session (or OpenCode's undo, which deletes the reverted
  messages) silently dropped out of every total on the next full reparse; so did a
  Claude/Copilot log that got shorter (Copilot compacts its chat log without requests
  removed in the chat). Kept usage lives in private `agg["_retained"]` and is re-added
  after every reparse. **It is found by identity, never by comparing totals alone**:
  usage also moves between rows without being deleted (Hermes' main model changes, a
  timezone change re-buckets local dates, an OpenClaw fork takes over its parent's
  copied responses), and one refresh can bring a deletion and a same-sized retry.
  A store session that is gone keeps its whole last-known contribution and is flagged
  `retained` + `archived` (no rename, no timeline, never "live"); if it comes back,
  the source's copy replaces it. OpenCode messages deleted from a session still there
  are kept by message id from per-message summaries in private `_store_detail`
  (`retained_usage` flag, drawer note); a session emptied and used again keeps its old
  messages. Ids hold across OpenCode's V1/V2 copies (the migration keeps them and V1
  has no forks), so a V2 session that falls back to its V1 rows keeps what was written
  since. A shortened Claude/Copilot log keeps what each dimension's totals lost,
  capped so moved usage is never kept; the ids of the records it lost (`_retained.seen`)
  seed every later parse's seen-set, a full reparse included, so restored lines are
  not recounted. A kept row the source lacks takes the full shape its parser indexes
  (`_RETAIN_BLANK`); a partial one made the next append fail. Message and log shortfalls are
  measured only when the SOURCE changed and both parses carry the same `_parsed_under`
  (CACHE_VERSION): **a parser fix that lowers counts must bump `CACHE_VERSION`**, or
  retention will keep the old figures. Hermes and OpenClaw keep whole deleted sessions
  only; Codex is only ever deleted whole (archived) and has no record identity for a
  shortened-then-restored log; Copilot `.json`, Antigravity and Copilot SDK are one
  conversation per path; Cursor keeps its own row history.
  Store sessions now keep their full native `_sid` (the visible id is only eight
  characters; OpenCode's repeat within minutes), which also makes OpenCode renames
  resolve. Entries written earlier match on the short id only when unambiguous (else
  also on `start`); ambiguous ones are neither kept nor compared. `_store_detail` also
  holds each store session's tools/hourly and OpenClaw's counted response keys, so a
  fork never recounts a deleted parent's responses; a store entry without it reparses
  once, even on an unchanged signature. `_retained`, `_store_detail` and
  `_parsed_under` are never exported to peers; the merged usage is. No cache-version
  bump. Like archived sessions, kept usage cannot be re-derived: `--rebuild` and the
  warned Rebuild / Delete cache actions drop it, as does `load_cache()`'s fallback for an
  unlisted version (it keeps archived entries only), so list each migrated version as
  compatible. See `tests/test_retention.py`.
- A failed full reparse leaves the previous ledger entry and signature intact; the
  next refresh retries it. Parser failures propagate to `_refresh_locked`, which reports
  the source, path and exception on stderr even for background refreshes.
- Incremental parsing stages a deep copy and commits it only after parsing succeeds.
  A failed append leaves the previous aggregate and byte offset intact, so retrying
  cannot count a partly parsed append twice. Failed cache saves retain pending flags
  and retry. An unreadable ledger is preserved and blocks saving until restored and
  restarted, or explicitly deleted through the existing warned cache action.
- Payload construction and cache actions share `_refresh_lock` with parsing. Aggregates
  mutate in place, so copying only the outer file list is not a consistent snapshot.

## Usage explanations, history recovery and source health

Private `AgentTelemetryNative/project-names.json` preferences map historical project
labels and explicitly relocated local roots at presentation time. Use
`native.set_project_preferences()` to validate/save them. Never rewrite transcripts,
ledger entries or peer exports for a folder rename; no cache bump/rebuild is needed.
See `docs/project-relocations.md` for migration and compatibility-link guidance.

`ledger_backups.py` keeps private byte-preserving snapshots in `.usage-backups/`
beside `CACHE_PATH`. Serialize create/preview/restore with `_refresh_lock`. Routine
saves try one scheduled snapshot per UTC day; failures surface but do not prevent
saving. Update/cache-reset safety copies are required before destructive work.
`POST /api/backups` uses `_csrf_ok()`; restoring additionally requires a one-use,
five-minute preview ticket bound to the candidate/disk digests and parser generation.
Keep the current ledger before replacing it, and retain every validated restored
entry, including old live/archived entries. Never rebuild to restore. A corrupt-file
safeguard is retained but is not an in-app restore candidate. Backups are private user
data; never commit, share or package them. They do not alter the ledger schema.

`session_timeline.py` supplies on-demand `GET /api/session-timeline` detail only
after resolving the full native ID, source device, ledger entry and discovered
source path. Never accept a caller-supplied filename. Reads are bounded and return
only event kinds/timestamps/model/tool labels/numeric usage and per-log agent ordinals, not prompts, arguments
or account data. Keep token-count/usage-record handover and fork/block dedup aligned
with `parser.py`. Date bounds filter returned events, not the parsing state needed
to identify earlier model/replay/usage context. Local Claude/Codex and Copilot SDK events include recorded model/effort changes,
subagent request/lifecycle markers and available session/turn lifecycle events.
`view=activity|all|requests|tools|compactions` filters before the event cap; Activity
is the drawer default. Claude tool requests are not proof of execution, and a
background tool return is not proof of completion. Deduplicate source/ledger
compactions by timestamp and agent ordinal. Remote/deleted/unsupported sources
use retained daily/compaction detail. Missing metadata remains unavailable.

`diagnostics.py` tracks scan counts and static, actionable error categories in memory;
discard exception messages and paths. `GET /api/diagnostics` is local and origin guarded.
Never add these details to `/api/health` or peer exports. The maintenance Settings UI
lives in `static/maintenance.js`. New frontend harnesses run with Node alongside
`tests/test_frontend.js`: `test_insights_frontend.js`, `test_timeline_frontend.js`,
and `test_maintenance_frontend.js`. `tests/preview_features.py` uses mock data only.
