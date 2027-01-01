# Field conventions that differ by source

Counting rules that look like bugs and are not. Read before "fixing" a total.

- **Haiku 5.5 has per-request pricing tiers.** Verified against Anthropic's
  [pricing page](https://platform.claude.com/docs/en/about-claude/pricing) on 2026-10-12:
  input/output are $0.10/$0.50 per Mtok up to 100K prompt tokens, $0.50/$2.50 above
  100K. Input includes cache reads and writes, excludes output/reasoning. `lc_in`,
  `lc_out`, `lc_cc5`, `lc_cc1`, `lc_cr` and `lc_asst` are subsets used for pricing,
  never additional usage. The existing eight-response dedup window also bounds
  `state.haiku_context`; a streamed threshold correction reprices the request's earlier
  date/turn/skill contributions without changing counts. Old archives/peers and other
  tools lacking this metadata use the short-prompt rate.

- **Claude compactions are durable session events, not inferred model usage.**
  `agg.compactions` maps boundary UUID → timestamp, local date, manual/auto/unknown
  trigger, before/after context sizes and duration in milliseconds. An id-less older
  boundary uses its UTC completion timestamp as a stable fallback. Record only
  completed `system/compact_boundary` events; the summary and `/compact` command
  add no event, prompt, reply or token. Inline sidechains are not the parent's events;
  child transcripts keep their own. Never store summary text or price context sizes.
  Missing numeric fields are `None`, including malformed/negative/bool values; zero
  remains zero and context increases remain visible. An absent map on an old archive
  means unknown, while an empty map on a parsed log means zero observed events.
  Session summaries/export carry the events. Date/tool/project/device filtering applies;
  model/provider filters cannot attribute an event with no recorded model. Such events
  only make a compaction-only day visible when no model/provider filter is selected.
  The drawer states the events' date-only scope when billed model filters are active.
  Completion can extend session start/end but never advances billed active time or
  creates a record/hourly usage row. What the compaction's own request cost is counted
  separately: "Compactions' own requests" below.

- **Compactions' own requests are recorded usage, from a file of their own.** The request
  that writes a compaction's summary never reaches the transcript. Since 2.1.340
  (2026-12-10) Claude Code logs each one with its exact usage in
  `<session>/subagents/model-calls/calls.jsonl.record`, one file for the session and its
  subagents. Per call: a `sent` attachment (`sent.model`; `sent.from.runs[].agentId` says
  whose messages were summarized, none for the main chat), a user record, and a `came`
  attachment (`requestId`, `usage`), linked by `parentUuid`. An aborted call has no usage.
  - `parser._claude_model_calls()` gives each transcript its own calls and
    `_add_model_calls()` counts each request id once, kept in `agg["model_calls"]`
    so a later reparse works without the file. It adds tokens, cost, the hour and the
    context bucket, but no reply, turn, skill or active time: nobody saw an answer.
  - `update_file()` looks at the file even when the transcript hasn't changed.
  - Only `source: "compact"` is read. Before adding another source, check that its request
    ids are in no transcript; until then the estimate below covers it.
  - Checked on 189 calls: none was in a transcript, and each fell beside one compaction.

- **Requests Claude Code doesn't log are added as an estimate, never as recorded usage.**
  Claude Code bills requests that never reach the transcript: session titles, replies
  interrupted before anything was written, and compaction summaries in builds before
  2.1.340 (newer ones record those, see above). Without them "Input"
  came to under 1% of the real figure and cost ran 2-3% low. The only trace is the
  `cost-state` record a main transcript gets as a run of the program ends: `startTime`, and
  per model the session's running totals (`modelUsage`: input, output, cache read, cache
  write with its 5m/1h split in newer builds, web searches), subagents included. It carries
  no timestamp, and no request count.
  - `parser._claude_cost_state()` closes a run at each one and stores, per model, what the
    totals grew by minus what this transcript recorded meanwhile, never below zero, in
    `agg["unlogged"]` = `{start, closed, runs: [{first, after, end, before, gap, days}]}`.
    A model's `(fast)` and `(US)` rows count against its one total. A total that fell, or
    didn't move, is an older copy and closes nothing.
  - `dashboard._with_unlogged()` then takes off the usage of every subagent transcript whose
    span overlaps the run, anything a shortened log lost (`_retained`) and the recorded
    compaction requests (`model_calls`) that fell inside the run, and returns
    copies with rows and session raised and the raised part alone in `row["est"]`. The
    ledger itself keeps only recorded usage. Every consumer that sums `records` or
    `sessions` for display goes through it: payload, summary, native list, Replay, editor.
  - **Every rule can only lower the figure.** A run that ended without a record (a crash) or
    one still open adds nothing until a later record covers it.
  - **Dates are approximate.** The amount goes on the days of the run's compactions, weighted
    by `preTokens`; without one, on the run's last day. `hourly`, turns, skills and active
    time have no such figure and don't include it, so their sums stay a little below the totals.
  - **Forks.** A forked chat starts with the original's totals *and* its `startTime`, and
    after a compaction it doesn't copy the earlier replies, so its first run would claim them
    all. Of the chats sharing a `startTime`, only the first to close keeps its first run.
    Chats launched in the same millisecond share one too; that costs a title request each.
  - Peer exports carry `unlogged` with the exporter's own `_retained` and `model_calls`
    already taken off (neither is exported), and
    `_unlogged_runs()` checks the shape: a device can send anything.
  - The payload marks a touched row with `exact`: the recorded part, or `null` when the row
    is only an estimate. "Exact tokens only" shows that part; sessions have `exact_days` and
    `exact_model_days`. A model seen only in the estimate isn't listed as one the chat used.
  - Haiku 5.5's estimate uses the short-prompt rate: the totals don't say how long a prompt was.
  - Checked against Claude Code 2.1.358 talking to a local stand-in for the API that kept its
    own bill: resume (totals carry on, same `startTime`), `/clear` (new session, totals at
    zero), `/compact` (the difference is exactly that request), forks before and after a
    compaction. On 60 real sessions with totals from the first request, the result never went
    over Claude Code's own cost and matched it in 51; the rest missed a title request.

- **Codex compactions use the same durable event view.** Record only top-level
  `type:"compacted"` checkpoints, keyed by `compaction_response_id`, then `window_id`,
  then UTC completion timestamp. Lifecycle `ContextCompaction` completions and
  `context_compacted` notices are twins, not extra events; starts/failed attempts
  add nothing. The existing fork replay guard excludes inherited checkpoints.
  Copied `replacement_history` can contain the large-line skip strings: checkpoints
  bypass that shortcut for event metadata only. Formerly skipped checkpoints must
  not advance/reset the old usage parser's replay clock. Never import copied messages,
  tools or `latest_token_usage_record` (a resume snapshot, not a new model request).
  Type and context sizes are not recorded by Codex and remain unknown. Some
  ContextCompaction completion records carry started_at_ms/completed_at_ms.
  Duration uses their difference only with an explicit top-level response_id ->
  turn_id/thread_id chain and a one-to-one match within that recorded interval.
  Missing/invalid timing, mismatched scopes and overlapping candidates stay unknown.
  The drawer labels missing trigger/context fields "Not recorded" and unmatched
  duration "Unavailable"; never present a known completed event as unknown or infer
  manual/auto from adjacent prompts. Timing conflicts remain sticky while retained;
  replayed checkpoints whose correlation state was evicted cannot be rebound.
  An ambiguous interval clears prior durations even for evicted checkpoints.
  Lifecycle records enrich existing checkpoints only; never count them again.
  The bounded private parser state compaction_timing.version backfills available
  Codex logs once, transactionally, without changing event/aggregate shape or cache
  version. Archived metadata stays unchanged. Never rebuild to recover durations.
  Real compaction `token_usage_record` usage stays in the existing token/cost totals;
  events add no usage. Old archived/mirrored entries missing metadata stay unknown.

- **One Claude response is several records, and a resume can replay them all.** Claude
  Code writes one `type:"assistant"` record per content block (thinking, text, each
  tool_use), each repeating the WHOLE response's `usage` — so tokens, cost and "assistant
  msgs" count once per `(message.id, requestId)`, and a later block adds only what grew
  (`output_tokens` streams upward: 1 on the first block, 388 by the last). Tool calls
  stay per record — each record carries its own block. Separately, resuming a session
  can rewrite its whole history into the same file (same `uuid`s and timestamps, newer
  `version`), so any record whose `uuid` was already seen in that file is skipped —
  `state.seen_uuids`, 12 hex chars per record, persisted for incremental parsing.
  Summing records instead inflated Claude usage ~2.3x (Sep 2026: 3.16B for 1.35B billed).
- **A session's model is ranked on the whole file, never on what one parse saw.** A log
  is parsed in pieces as it grows, so a tally kept inside `parse_claude` holds only the
  newest piece: a session of 2.2M Opus tokens was labelled "Sonnet 5.5" after 15 records
  of it, and listed first in `models`. `dom_model` comes from the file's own `records`,
  as Codex's already does. A session nobody has appended to since keeps its
  old label until it is.
- **"Your prompts" are what the person wrote, in Claude and in Codex.** A message another
  agent sent is not one, and neither is the task a parent gives its subagent.
  - AgentTelemetry puts one bracketed line above each message it delivers.
    `parser._delivered()` reads it: `_DELIVERED_OWN` lists the lines above what the person
    sent from the app, which count; any other is another session, an agent or a notice.
  - Claude Code logs all of these as `origin.kind: "peer"`, idle or queued, and wraps the
    idle ones in its own words, which must not decide what a turn was about.
  - Codex logs them like typed messages, so there the line has to open the text: a person
    can quote one. A subagent's user messages are its parent's, unless its log has
    `inter_agent_communication_metadata`, which keeps the parent's apart.
  - On 2026-12-17 to 31 one machine went from 774 to 422 prompts in Claude
    and from 1,970 to 1,592 in Codex.
- **A Claude "prompt" is only what the user typed.** Newer builds stamp `origin.kind` on
  a user turn (`human`, `peer`, `task-notification`); anything not `human` is dropped,
  except a `peer` message the person sent. So are `textNotTyped`, `hostSaysNotTyped`, every
  `isMeta` record — screenshot captions (older builds omit `turnCompanion`), skill bodies,
  slash-command expansions, "Continue from where you left off." after a limit stop — plus
  `isCompactSummary`, and records opening with a slash-command wrapper,
  `<task-notification>` or "[Request interrupted by user". Slash commands never count, a
  queued "/compact" included. Assistant records with model `<synthetic>` are Claude Code's
  own notices (zero usage), not replies. Before this, ~14% of prompts were never typed.
- **A prompt typed while Claude is working is not a `type:"user"` record.** Claude Code
  queues it and writes `type:"attachment"` with `attachment.type == "queued_command"`,
  so the user branch never sees it — that silently undercounted prompts by ~23%.
  Count it, but only `commandMode == "prompt"` (`task-notification` is the harness
  telling itself a background task finished), with non-empty text that isn't an
  `<ide_opened_file>` / `<system-reminder>` injection riding the same channel. Do NOT
  dedupe against `user` records by text: the same words seconds apart are usually the
  user pressing enter twice, and `source_uuid` does not link the two. Codex logs a steer
  as an ordinary `UserMessage`.
- **Replay's courtesy counts are a subset of prompts.** `courtesy[day] = [readable,
  please, thank_you]` counts Claude Code/Codex prompts whose text could be read, minus
  slash commands and messages relayed from other agents or sessions, so `readable` can be
  below `user` for the same day. It is local only; see [docs/replay.md](../replay.md).
- **User turns** land in two different places: Claude/Claude Desktop/Codex write them
  to a `(user)` marker row in `records`; Copilot/Cursor write them onto the model row.
  Neither writes both, so summing `r.user` across all records is correct — but a check
  that assumes one convention will report a phantom bug.
- **`reason` is a SUBSET of `out`, never additive** — Claude's
  `usage.output_tokens_details.thinking_tokens` and Codex's `reasoning_output_tokens`
  are both already inside `output_tokens`. The UI shows it as "of which reasoning"
  without stacking; anything that adds it to a token total is double-counting.
  A source that logs reasoning *beside* output (OpenCode from 1.3.16) is folded into
  `out` by its parser, so the rule holds for every record.
- **`cc5 + cc1` can disagree with `cc` by a few hundred tokens.** Anthropic itself
  occasionally logs `cache_creation_input_tokens: 0` alongside a non-zero
  `cache_creation.ephemeral_1h_input_tokens`. Both are recorded as-is; cost uses the
  tiered fields. Seen once in 813 rows, worth ~$0.003 — upstream, not ours.
- **Request options become model rows.** Claude's `usage.speed == "fast"` and a Codex turn
  on the Fast service tier append `FAST_SUFFIX` (" (fast)"); Claude's
  `usage.inference_geo == "us"` appends `US_SUFFIX` (" (US)").
  `price_of()` strips them: fast mode reads `FAST_PRICING` (a model with no published fast
  rate prices at zero, not at a guess) and US-only multiplies every rate by 1.1. Web
  searches (`server_tool_use.web_search_requests`) land in `ws` and `_cost()` adds
  $10 per 1,000. Claude's three options do not occur on this machine yet; Codex Fast turns
  first appeared on 2026-12-09.
- **Cache writes with no published write rate bill at the input rate**, never $0 — `_cost()`
  falls back to it. Most OpenAI rows have cw5 = 0; GPT-5.6 and GPT-6 list 1.25x input.
- **`req` is one billed model call**, `asst` one visible reply. Codex, Copilot and Hermes
  fill `req`; for Codex both are non-zero and differ (a reply can take many calls), so the
  Sessions drawer shows "Model calls" separately rather than through the `asst||req` fallback.
- **`side` vs `subagents`**: Claude folds subagent tokens into the parent's stream
  (`side`); Codex spawns wholly separate sessions and only the parent's spawn COUNT
  (`subagents`) is knowable. Check both when asking "did this session delegate".
