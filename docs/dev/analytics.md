# Setup inventory, activity and active time

Payload fields that describe setup, what each prompt was for, and how active time is estimated.

## Setup inventory in the payload

This repository ships no recommendation view. The parser and `build_payload` still produce
the setup inventories below (`ctx`, `reads`, `installed`, `context_files`, `skills`,
`mcp_servers`, `mcp_inventory`, `codex_effort`) because they are ledger-backed and part of
the payload shape; an optional extension (see "Optional extensions" in [dashboard.md](dashboard.md)) may judge
them. Keep their shape stable, and never remove a field without considering archived entries
and `CACHE_VERSION`.

**MCP attribution differs by tool.** Claude Code names MCP tools
`mcp__<server>__<tool>`; Codex keeps the bare tool name and puts the server in a
separate `namespace` field (`"mcp__azure"`). `parse_codex` normalises to Claude's
shape — without that, an MCP tool is indistinguishable from a built-in and every
Codex server looks unused. Configured servers come from `~/.claude.json` and the
`[mcp_servers.*]` blocks of `~/.codex/config.toml` (parsed by regex, not tomllib,
which is 3.11+).

**Setup inventories** (payload fields in brackets): instruction files over 8 KB, with the
bytes actually sent and the requests that carried them
(`context_files`, sizes only, never contents). `_context_files` follows each agent's own
loading rules, which differ:
- **Claude Code** reads ~/.claude/CLAUDE.md, then `CLAUDE.md`, `CLAUDE.local.md` and
  `.claude/CLAUDE.md` in the cwd and *every* directory above it, home included. From
  2.1.277 a project with none of those gets its `AGENTS.md` instead (both with the
  `agents-md@builtin` "claude-md-and-agents-md" setting). That entry carries `since`, so
  older requests aren't priced. A file records only its newest version (`cliver`), so
  `since` is the earliest *last* day among the sessions there that ran 2.1.277+: it can
  start late, never early. Before this, this repo's own 37 KB AGENTS.md was never counted.
- **Codex** reads `~/.codex/AGENTS.override.md`, else `AGENTS.md`, then walks from the
  git root DOWN to the cwd. It takes at most one file per directory (the override wins)
  and stops at `project_doc_max_bytes` (32 KiB) in total, so `sent` can be less than
  `bytes`. Walking up past the git root counted files Codex never reads.

The other inventories: sessions that open heavier than the user's own leanest 10% (`open_ctx` on each
session: the first request's full input); re-reads of unchanged files and reads inside
build / dependency folders, with the tokens they returned (`reads`, Claude Code — note it
already answers an unchanged re-read with a short stub, so this rarely fires); installed
skills and subagents unused over ≥ 14 days (`installed`, description lengths only); MCP
servers used for ≤ 10% of the tools they offer, or used in one project while loaded in
several (`mcp_inventory.loaded/calls`, per project). Inventory calls retain their
source and distinct tool names before the top-tools table folds its long tail into
"(other)"; a zero-call claim must use that complete inventory.

The payload carries three signals most tabs don't use: `attributionSkill` (which Skill
drove a request — this is how "/dataviz cost you $20" is possible), a per-request
context-size histogram (`agg["ctx"]`, bucketed 0-50k / 50-150k / 150-400k / 400k+),
and the MCP servers configured in `~/.claude.json` (`_mcp_servers()`), comparable with
`mcp__<server>__*` tool calls. Server names are matched loosely — the same server
appears as `claude-in-chrome` and `Claude_in_Chrome` across versions, and
`google-workspace` shows up in tool names as `workspace`.

## Activity — what each prompt was for, and whether its edits landed

`agg["activity"]` (`"date\tmodel\tcategory"` → turns, edits, oneshot, retries and token
fields) comes from the ACTIVITY block in `parser.py`; the payload ships it as `activity`,
costed per row by `_cost()`.

- **Classified by what the agent did, not by guessing from words.** `_classify_turn` looks
  first at the evidence: an edit makes it a build/fix/refactor turn — or `docs`/`test` when
  every edited file is documentation or a test (`_file_kind`); a spawned agent is `delegate`;
  otherwise the shell commands it ran decide (`_cmd_kinds`: a test runner → `test`, a
  writing `git`/`gh pr` → `vcs`, an installer/builder/deployer → `ops`), then the tool mix
  (`mcp` → `data`, web → `research`, reads/shell → `explore`). The prompt's wording only
  settles what an edit was FOR and what a tool-free turn was: `_prompt_intents` scores
  weighted word lists and the highest total wins, ties by declaration order.
  Categories: build · fix · refactor · test · docs · review · explore · research · data ·
  plan · delegate · vcs · ops · chat. `_LEGACY_CATEGORY` maps ids older caches used.
- **Tool kinds come from the names each agent actually logs** (`_TOOL_KIND`). Codex's
  `exec`/`exec_command`/`write_stdin` are shell, `apply_patch` edit, `update_plan` plan,
  `view_image` read; a Codex subagent spawn is its `SubAgentActivity` "started" marker.

- **A turn is one typed prompt plus everything until the next one.** It opens at the same
  places prompts are counted (`_turn_open`), so the prompt filters above decide what a turn
  is. A queued steer does NOT open a turn — it redirects the running one. A subagent's file
  never opens one: its work is the parent's delegation turn. A Claude session that replies
  before its first counted prompt (it opened with a slash command, `isMeta` text or a task
  notification) gets an *implicit* turn (`imp`): its tokens are classified and costed, but
  it adds nothing to turn, edit, one-shot or retry counts, since nobody typed a prompt.
  Without it that work reached no Activity row at all. Another agent's message opens one
  too, unless it arrives while a turn is running: then it only redirects that turn.
- **The prompt's text never reaches the cache.** `_prompt_intents()` scores it on arrival
  and keeps only small per-intent numbers; the running turn persists in `state.turn` (incremental parsing).
  `activity_of()` adds the still-open last turn read-only, since nothing will close it.
- **Retry (rework)** = a file edited again after a *check* ran — a command that tests,
  builds, lints or runs the project (`_cmd_kinds` → "check"; a lookup like `rg`/`cat`/`git
  log` never is). Each check marks every file edited so far; editing a marked file counts
  one and re-arms it. `oneshot` = an editing turn with none. `retry_cost` is the whole turn's cost, not the
  redo alone, so a consumer compares it with `edit_cost` (all editing turns) to get an
  excess from the user's own averages rather than a guessed fraction.
- **Codex edits come from `patch_apply_end` / `item_completed:FileChange`**, the one place
  every build records each file a patch touched — Codex Desktop applies patches from inside
  its `exec` JS tool, which never shows as `apply_patch`. Once a rollout shows either event,
  `apply_patch` calls stop counting for activity so an edit isn't counted twice. The very
  first event follows the `apply_patch` call that was already counted, under the name the
  patch text used (usually relative, the event's is absolute), so `_codex_edit_event`
  re-keys that file instead of counting it again. Otherwise 10 of 37 rollouts here held the
  same file under two names.
- **Codex commands come from `item_completed:CommandExecution`**, which has the command as
  it ran (`["/bin/zsh", "-lc", "<script>"]`). Since 2026-12-12 most `exec` programs only
  say `await eval(load("cmd"))(...)`, so their text no longer names a command: 18 of about
  330 test runs were seen. Once a rollout shows one of these records, the text isn't read.
  Older rollouts are still scanned for `cmd:` strings; a program whose commands can't be
  read is neither a check nor a lookup. `user_shell` (your own "!" command) and
  `unified_exec_interaction` (input to a running one) are skipped.
- Turns are attributed to the model that answered most; tokens split by the model that
  actually produced them.

**MCP inventory** (`mcp_inventory` in the payload): Claude Code announces the tools each
session is offered as `type:"attachment"` / `deferred_tools_delta` records (names only —
full definitions load when searched for). `agg["mcp_offered"]` keeps {server → first date,
tool names}; the Tools tab's MCP table reads used / offered and sessions loaded from it.

## Active time — a gap-capped estimate, not wall-clock length

`records`/`sessions` carry `active` seconds: the sum of gaps BETWEEN consecutive real
turns, counted only when the gap is <= `ACTIVE_GAP_CAP` (300s, `parser.py`) — the same
heuristic WakaTime/RescueTime use. It is a lower bound on time actually spent driving
the tool, deliberately not `end - start`: a Codex session resumed after three days away
must not report three days of "active" time. Formatted client-side by `fmtDur()`.

- **Computed at the same choke point every source already shares**: `_bump_time()`
  receives a real timestamp at every one of its 11 call sites, so `_active_gap()` sits
  right next to it rather than duplicating cap logic per source.
- **Single-session sources** (Claude/Claude Desktop, Codex, Copilot, legacy OpenCode —
  one file per session) persist the last-event timestamp on `agg["_active_last"]`,
  because Claude/Codex/Copilot-jsonl parse incrementally (byte-offset resume): the
  function only ever sees the NEW lines, so the previous timestamp must survive across
  calls or every incremental chunk looks like the start of a fresh burst. A fresh
  `_blank_agg` (full reparse) correctly resets it to `None`.
- **Multi-session sources** (Cursor, OpenCode's SQLite DB, Hermes — one store holding
  many unrelated sessions) use a LOCAL dict keyed by session id instead, never
  `agg`-level: these are always fully reparsed from scratch on change (see
  `update_file`), so nothing needs to persist, and persisting at the `agg` level would
  incorrectly bridge a gap across two different sessions in the same store.
- **Not every timestamp in a source is a real turn.** Hermes' `session_model_usage` is
  one SUMMARY row per (session, model) pair — its `first_seen`/`last_seen` span the
  whole pairing, not a single turn — so it must never feed a gap calculation; only the
  `messages` table's per-row timestamps do. Codex's `token_count` event and Copilot's
  `_copilot_apply_request` ARE legitimate per-turn signals (same events `_bump_time`
  already used for the activity heatmap), so both participate normally.
- **Copilot legitimately measures near-zero.** Its interactions are one-shot
  completions, not an agentic tool loop, so consecutive events are usually well over
  the 5-minute cap apart. That is the heuristic doing its job, not a parsing gap.
  Completed mutation-log requests are finalized in their recorded request order;
  iterating a set would make active-time gaps change between reparses.
- Cursor, OpenCode SQLite, Hermes and OpenClaw retain per-session `records` keyed by
  date/model. Payload records use each session's project; session days price each
  model and cache tier before summing. `model_days` allows filtering secondary models.
  Copilot additionally retains an `exact` contribution per record, with `exact_days`
  and `exact_model_days` in the payload; exact-only excludes its estimated component.
  Older archived stores cannot recover missing detail: show `detail_limited`, never
  fill a session's days with the whole database's usage.
- The positional `s.days[date]` array preserves its first ten slots and appends fields:
  `[cost,in,out,cr,cc,asst,user,tools,prem,active,req,cc5,cc1,reason,ws]`.
  `static/core.js`'s `clipSession()` also reads older ten-slot entries.
