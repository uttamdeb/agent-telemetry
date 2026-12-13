# Replay 2026

A one-minute, chapter-by-chapter recap of the year with coding agents, built on this
machine from the ledger. The sidebar's **Replay 2026** button opens a full-screen player;
everything can be saved as an MP4 (the whole film or one chapter), a PNG per chapter,
three summary cards, or a ZIP of all of them. No AI calls and no installs. The only network
request is the open-source check: making a Replay asks GitHub which of the projects'
repositories are public (below), and so does a device answering for another device's Replay.

## Where the facts come from

`GET /api/replay` → `dashboard.build_replay()` → `replay.collect()` + `replay.profile()`.

- **Fresh every time.** `build_replay()` runs one incremental refresh (`_refresh_locked`)
  before reading, so the film includes the last minute too, not just the last background
  refresh (about 20 ms on a warm ledger). A refresh that fails is written to stderr and the
  Replay is built from the ledger as it stood. Meanwhile every paired device is pulled once
  more (`sync_peers_now()`: 4 s per address, `REPLAY_PEER_BUDGET` = 6 s in all), so their
  latest days are in it too; one that doesn't answer keeps its last copy. The page fetches
  `/api/replay` on every opening, and again when a Replay left open comes back to view on
  a new day.
- **Every device is named.** `profile.device_list` holds this device and each paired one:
  whether its usage is in, when its copy is from, whether it answered just now. Under the
  coverage line the page says "From Studio Mac and Desk PC", and calls out a device that
  didn't answer ("its usage is in through Dec 6, from its last copy (Dec 8, 10:36 AM)") or
  never shared ("isn't in this Replay"); a copy older than 15 minutes counts as not
  answering (`devicesNote`).
- **Rows.** The same de-duplicated aggregates `/api/data` reads (`_replay_files()`: this
  device's ledger plus paired devices' mirrors, display aliases and relocations applied),
  flattened to one row per day, tool, device and project. Archived and retained usage is in
  them, as it is in `/api/data`. Only 2026, up to `replay.window(today)`: today plus
  `AHEAD_DAYS` (2), because each device dates its rows in its own time zone and a paired
  device can already be up to two dates ahead (time zones span 26 hours).
- **The covered range** runs from the first active day to `profile.through`: the day the
  Replay is watched, or a paired device's later date. A quiet today still counts as covered,
  so the welcome card, the coverage line and the year strip end on the viewing day.
- **Prompts** are the `user` counts, the dashboard's "Your prompts". **Tokens** are
  input + output + cache read + cache write, as recorded.
- **Chapters adapt to the data** (`replay.chapters()`, the prototype's rules): the project
  chapter needs 5 active days (otherwise "Your go-to tool"), the week needs 4 complete
  weeks, the streak 3 days, active time a full day, courtesy at least one please or thank
  you, open source a checked public repository with a license, the favorite model a named
  model that answered. An empty year shows an empty state, not a film.

## Your favorite buddy (the model chapter)

After "It all adds up", the model that answered with the most tokens (input + output +
cache read + cache write, as recorded), whichever tool ran it: a Claude model run inside
Copilot counts for that model here, though the rest of the dashboard attributes it to
Copilot. `collect()` adds up tokens per model and day (`models`); `profile()["model"]`
(`_favorite_model()`) has its name, maker, tokens, share, active days and dates, how many
models answered, and the next two.

- **Names** are the dashboard's display names (`replay.model_name()`). Fast-mode and US-only
  rows (`parser.FAST_SUFFIX`, `US_SUFFIX`, in either order or both) are the same model. A
  model named by a file path (a local server reporting the file it loaded: absolute, or
  relative with a weights extension such as `.gguf`, or three or more parts) keeps only the
  file's name (no URL query or fragment), taken after the request options are set aside
  and before the name is shortened, so no folder is shown or travels in a copy, and the
  other device reads the same name again. An `owner/model` id stays whole. Rows with no model that answered
  (`(user)`, `Unknown`, Cursor's `Auto`, `(synthetic)`, Codex's `codex-auto-review`) are
  under `""`: never the favorite, but counted in the whole.
- **The share** is of the year's tokens (`profile()["tokens"]`) where that is more than the
  models account for: tokens no named model answered, and a device whose copy names no
  models (an older version) or only its top 200. It is sent unrounded and is 1 only when
  this model answered every token.
- **The maker** is `parser.vendor_of()`; "Other" says nothing ("Made by …" is left off).
- **Every device counts**: a paired device's aggregates carry their models, and a copy
  (`portable()`) carries `models` (`{name: {date: tokens}}`, the top 200) since 2.3.14. A copy
  from an older version has none: its tokens count in the whole, its models aren't guessed.
- The film shows the share (never "100%" while another model, or a device that doesn't name
  its models, had some; never "0%"; one model for every token says "All of your tokens" and
  "The only model you worked with all year"), its tokens and active days, its days on the
  year strip, and the next two in ink. Five seconds, so a full film is about 65 seconds.

## Project identity

Two folders with the same name are two projects. The identity is:

| Row | Identity |
|---|---|
| This device, with a recorded working directory (after relocations) | `("cwd", device, path)`; Windows paths compare case-insensitively |
| This device, no directory (editors that record only a workspace name) | joins this device's folder of that name **only if there is exactly one** |
| A folder renamed by a display alias (its folder name differs from its label) | joins the one folder that really has that name; two renamed folders that shared a name stay apart |
| A paired device | `("label", device, label)`: peer exports carry no working directory, so peers never join this device's projects or each other |
| A device reached another way (below) | `("copy", device, id)`: its copy names each project by label only, under an id that means nothing outside that copy |

The home folder and placeholder labels ("(unknown)", "Claude Desktop", …) are not projects.
When two shown projects share a name, the one with a folder gets its shortest
distinguishing parent folder and a peer's gets its device name. Ids sent to the page are
hashes; full paths never leave the server.

## Devices reached another way

Pairing is one way to reach the owner's other devices; a downstream build can add others
through `dashboard.REPLAY_SOURCES` (Pro asks the devices on its account). Each source has
`refresh(budget)`, run beside `sync_peers_now()` while Replay is made, and `copies()`,
which lists its devices with their status and, when one shared, its year in
`replay.portable()` form.

- **A device's own copy** comes from `dashboard.replay_portable()`: one incremental refresh,
  then this device's own aggregates only (never a paired device's mirror), display aliases
  and relocations applied.
- **What a copy holds** (`portable()`, format 1): rows per day, tool and project (tokens,
  prompts, responses, requests, active time, and the missing/estimated flags), hourly
  activity, the please/thank-you counts, tokens per model and day (`models`, since 2.3.14),
  the projects whose checkout is a public, licensed GitHub repository (`open_source`, since
  2.3.14, below), the last day it covers, the device's pairing id,
  and a sample of conversation fingerprints. No folders, file names, session titles, branches or prompt
  text: a project is its label, under an id (`p1`, `p2`, …) that means nothing outside the
  copy. `collect(copies=…)` checks every field again, because a copy comes over a network.
- **Nothing counts twice.** `conversation_ids()` fingerprints each conversation by its tool
  and the id in its log's file name, which is the same on every device that holds the log.
  A copy carries every `rate`-th fingerprint, chosen by value (`seen_sample()`: at least 64
  when there are that many). `_replay_copies()` compares the samples (`same_logs()`: a
  quarter of the smaller side shared):
  - a copy of this device's own logs (another app on the same machine) is left out;
  - of two copies of the same logs, the one covering later days is kept;
  - a copy and a paired device's mirror of the same logs: the later one is kept, and a
    paired device that gives way is left off the device list too;
  - a copy also names the device it came from (`device`, its pairing id), which settles it
    when the logs carry no ids to compare (Cursor's database, say): a copy of this device
    is left out, and one naming a device paired here is that device.
- **Without paired devices.** `build_replay(paired=False)` neither asks nor counts the
  devices paired here; the sources' copies still count. Pro's web view uses it when its
  owner doesn't share other devices' usage there.
- **Statuses.** A source reports each device as `ok`, `stale` (didn't answer now; its last
  copy is used), `off` (it shares nothing), `update` (online lately but didn't answer: it may
  need a newer version) or `offline`. The page names a device that isn't in and says why.

## Token coverage

A row is a floor when its tool didn't record every token: Cursor/Antigravity rows whose
availability is partial or unavailable, and any assistant/request row with no tokens. Copilot
rows whose exact subset is smaller than the total are estimates. The film, cards and
narration say how sure the total is:

| Rows | Film | Cards |
|---|---|---|
| some missing, the rest measured | "tokens, at least" | "At least" |
| some estimated | "tokens, estimated" | "Estimated" |
| both | "tokens" (no longer a floor; the ink note names the tools) | nothing |

The tokens chapter adds an ink note naming the tools. Nothing is invented to fill the gap.
A card's note keeps its first part when the tile is too narrow for "· includes cache reads".

## Please and thank you

`parser._courtesy()` counts, per local day, Claude Code and Codex prompts with readable text
and how many contain `please` / `thank you` (the reference's rules: whole words, nothing
else). Slash commands, tool wrappers and messages relayed from other agents or sessions are
not typed prompts and are skipped. Only counts are stored, never text. The counts travel to
paired devices (`courtesy` is in `_EXPORT_KEYS`: `{date: [readable, please, thanks]}`), so
the chapter adds up every device that shares them and says where: "this Mac" / "this
device", "your 2 devices", or "your other device". A paired device on an older version
shares none, and is left out of the count. Available logs without `courtesy_version`
reparse once (cache 66); archived logs have no text left to read.

The rhythm ("31 Monday afternoons") counts every device's hours too, each in its own local
time, and the days chapter says where: "on this device" or "across your 2 devices".

## Opening it from the editor extension

`/?replay=1` opens the player once on load. `replay.js` reads it before the dashboard
rewrites its address, then takes it off (`replaceState`), so a reload or Back doesn't open
it again. The VS Code / Open VSX extension's Agent desk button and the
`agentTelemetry.openReplay` command open that address in the browser.

## Open source (automatic)

The "You built in the open" chapter is in the film whenever the year has open-source work,
and skipped when it hasn't: there is nothing to switch on. When a Replay is made
(`build_replay()`, so also Pro's web Replay, which the device makes), each 2026 project's
checkout is read from disk, and only then is GitHub asked.

1. **Which repository.** The origin read from each folder's own `.git/config` (worktrees
   included, via `_checkout()`), as written in the remote: that slug is the name shown, and
   its repo part is the label.
2. **Which license, from disk.** `detect_license()` reads the checkout root's `LICENSE`,
   `LICENCE`, `COPYING` or `UNLICENSE` (any case, optional `.md`/`.txt`/`.rst`), at most
   64 KB each, and `license_from_text()` maps it to an SPDX id with narrow signature phrases
   after lower-casing and collapsing whitespace and punctuation. The order is the safety:
   the licenses that quote others go first (Apache, MPL and EPL name the GPL; GPL-3.0 names
   the AGPL; LGPL before GPL, since an LGPL 2.x quotes "the ordinary GNU General Public License,
   version 2"; BSD-3-Clause, which has "Neither the name of", before BSD-2).
   Covered: MIT, Apache-2.0, MPL-2.0, EPL-2.0, BSL-1.0, CC0-1.0, Unlicense, AGPL-3.0,
   LGPL-3.0/2.1/2.0 (2.x also under its older "Library" title), GPL-3.0/2.0, ISC, 0BSD,
   BSD-2/3-Clause. Anything else is "" and is not counted. **A project with no recognised license is never asked about: its name stays on
   this computer.**
3. **Is it public?** `replay.check_repository()` sends git's own discovery request,
   `GET https://github.com/{owner}/{repo}.git/info/refs?service=git-upload-pack`. It does not
   count against the REST API's 60-requests-an-hour-per-network quota, which is shared by
   everything on the connection and was routinely used up. A public repository answers 200
   with a body starting `001e# service=git-upload-pack`; a private or missing one answers 401
   (404 is read the same). No credentials, no proxy, a fixed `AgentTelemetry` User-Agent, six
   at a time, at most 80, and never more than the first kilobyte of the answer (a big
   repository's ref list follows it). A redirect (a renamed repository) is followed only to
   an `https://github.com/` address, at most three hops; any other, or one that can't be parsed,
   is treated as not public. A cut-off or garbled answer counts as unreachable.
   GitHub sees the repository names and this computer's address.

- Answers live in `<native support dir>/replay-open-source.json` (version 3: `repos`, `at`
  per repository, and a pause with its `paused_reason`) and are asked again after a day
  (`RECHECK_AFTER`); a repository that went public shows up the next day. Names compare
  case-insensitively, as GitHub's do: two spellings are one repository and one answer.
  Only `public` is read from a stored answer. Version 1 and 2 files, whose answers carried GitHub's license
  and name, still load; those fields are ignored and the license is read from the checkout
  at every Replay.
- A Replay waits for GitHub at most `CHECK_BUDGET` (5 s). A check still running carries on
  and keeps each answer as it comes, so the next opening has them.
- Rate limited (429, or 403 with `Retry-After` / `X-RateLimit-Remaining: 0` / a rate-limit
  message) pauses checks for an hour; GitHub unreachable pauses them for ten minutes, so an
  offline Replay doesn't wait each time. Both write to stderr.
- Only public repositories with a recognised license count. A private one answers 401 and
  stays out.

**Saying when the check couldn't finish.** `/api/replay` returns
`open_source: {candidates, checked, checked_at, status}`, where `candidates` are the
licensed repositories asked about and `status` is `open_source_status()`: `ok` (each has a
stored answer, or there is nothing to ask), `rate_limited` (GitHub's limit, from the stored
`paused_reason`, only while that pause lasts), `unreachable` (anything else that stopped the
last check), or `checking` (still running past the wait). The info panel
(`#replayOpenSource`, next to "Up to date as of") shows one muted line for the three that
aren't `ok` (`openSourceNote()` in `replay-scenes.js`), so the chapter
isn't left out without a word.

**Open source on every device (since 2.3.14).** A project worked on from another device has
no folder here, so that device names its own public repositories, and the chapter counts a
repository once however many devices it was worked on from ("across 2 devices"). Only
repositories GitHub showed as public in the last week (`replay.SHARE_MAX_AGE`,
`fresh_answers()`), with a recognised license file, are ever named: a private one's name
never leaves its device, and an older answer (kept through a GitHub pause), or one without
its own time (a version 1 store), shows in that device's own Replay but isn't vouched for
to another.

- **A copy** (`portable(repos=…)`; `dashboard.replay_portable()` passes
  `_replay_public_repos`): the device making it reads its checkouts and asks GitHub as
  above, waiting at most `REPLAY_COPY_CHECK_BUDGET` (2 s; a later answer is kept for the
  next Replay), and names each public one as `open_source: {project id: {slug, license}}`.
- **A paired device** names it per log in its export (`replay_repo`, per session for a file
  that holds several; `_export_repos()`), from the answers it kept when it last made a
  Replay or a copy (`_replay_shared_public()`, `_peer_repo_lookup()`). A store (OpenCode,
  Hermes, OpenClaw, Cursor) records no folder per session, so a session is the folder that
  device has under its project label when it has exactly one, as its own Replay resolves
  it; a session without its own `replay_repo` has none. An export never asks
  GitHub, so a paired device that hasn't made a Replay in the last week names none. The
  export's ETag includes those answers, so a repository that turns private leaves the next
  export.
- **The device making the Replay** (`collect()`'s `shared_repos`, merged in
  `build_replay()`): GitHub is asked only about its own checkouts. Each of another device's
  rows names its own repository (`row["repo"]`), since that device's folders travel as
  labels and two of them can share one. Where this device has its own answer from the last
  day (`RECHECK_AFTER`), it stands, even without a checkout here now (a "not public"
  too); an older answer, or a check that didn't finish, gives way to the other device's. `replay.shared_repo()` checks each name and license again,
  since they came over a network.
- Pro's copies and its web Replay name no repository, and ask GitHub nothing, when the
  owner doesn't share project names (`replay_portable(open_source=False)`,
  `build_replay(open_source=False)`).

## Drawing, motion and sound

`static/replay-scenes.js` is a Canvas 2D port of the Desk Cut generator (`desk.py`,
`token_counter.py`): the same layouts, fonts, paper grain and motion. Motion is timed in the
reference's 30 fps units and sampled at any time, so the player and the 60 fps export share
one drawing path. Long and mixed-script names wrap to two lines, then shorten with "…" by
whole grapheme clusters (CJK counts double).

`static/replay-media.js` synthesizes the 120 BPM score (a port of `score.py`) and the
token-counter ticks on the counter's beats. It matches `score.py` sample for sample except
the hi-hat/snare noise, which is a seeded generator here rather than NumPy's. The player
clocks motion from the `AudioContext`, so picture and music stay locked.

## Making it, in view

The film's own screen covers the wait (`making` in `static/replay.js`, `.rp-making` in
`replay.css`). On the first opening of a visit it reads in three real steps: "Reading your
latest logs" while `/api/replay` answers, then "Gathering 2026 from N devices" while the
year fills in day by day on a dot calendar (active days lit, quiet ones hollow, the days
still ahead faint) and the active-day count runs up, then "Writing your chapters" while the
timeline and score are made. "Your Replay is ready" fades into the poster frame. Later
openings show "Updating your Replay" only if reading takes more than 280 ms. A failed read
says why, says nothing was changed, and offers Try again. With reduced motion there is no
sweep, glow or pulse. While it shows, the player controls are inert.

While a video saves, the film plays the frames being encoded (every third one), the chapter
bars fill, and a card on the film shows the chapter, percent and Cancel. Share cards
shimmer until each PNG is drawn.

## Saving

- **Video:** WebCodecs `VideoEncoder` (H.264 High → Baseline fallback, 1080×1920, 60 fps,
  5 Mbps, keyframe every 2 s) and `AudioEncoder` (AAC-LC 48 kHz stereo; Opus if AAC is
  missing) into a fast-start MP4 written in JS: `ftyp`, `moov`, then interleaved `mdat`.
  The audio edit list skips the encoder's priming (measured by an encode/decode round trip;
  Apple's 2112 when that isn't possible) and AAC carries a `roll` sample group. Without the
  roll group AVFoundation trims the priming twice and the music runs 44 ms early. Safari's
  `AudioEncoder` hands over Apple's whole ES-descriptor cookie; `audioSpecificConfig()`
  takes the config out of it. Audio support is asked before rendering: with no AAC or Opus
  encoder, or when the audio encoder fails, the video is still saved, and the status says it
  has no sound and why. Both encoders are closed however an export ends (saved, cancelled,
  or failed), so a cancelled export never holds a hardware encoder.
- **PNGs and ZIP:** each chapter's settled frame on the lit desk with the small
  "AgentTelemetry · Replay 2026" mark; summary cards at 1080×1920, 1080×1080 and 1200×630.
  The ZIP is stored (PNGs are already compressed) with UTF-8 names.
- **Browsers** download the file. **Native apps** (`?nativeApp=1`) can't download blobs,
  so the page posts it to `POST /api/replay/save` (loopback, `_csrf_ok()`, base64 JSON,
  200 MB cap), which writes into Downloads under a fixed name pattern, checks the file's
  magic bytes and never replaces an existing file (`name (2).mp4`).

The share viewer and the player keep browser history, so Back goes card → gallery → player
→ dashboard, and a reload reopens where it was.

## Checks

- `python3 -m unittest discover -s tests -p test_replay.py`: identity (including three
  unrelated `api` projects across devices: 3 + 5 + 7 = 15, counted apart), coverage,
  chapters for rich/sparse/empty years, the favorite model (names, speeds, placeholders,
  every device, older copies), open source named by other devices, courtesy parsing and
  reparse, saving rules.
- `node tests/test_replay_frontend.js`: timing and cues, wording, every scene, slide and
  card drawn for rich, sparse and long-name profiles, MP4 box layout (edit lists, roll
  group, chunk offsets), Safari's cookie, ZIP CRCs.
- By hand for a visual change: render the chapters in Chrome and WebKit, export a chapter
  and the full film, and check them with `ffprobe` (1080×1920 H.264 60 fps, AAC 48 kHz
  stereo, equal durations), a full `ffmpeg` decode, AVFoundation (every frame and sample
  read back), and an audio cross-correlation against the score (0-sample offset).
