# Your devices: optional local-network sharing

Pairing, what an export carries, and how a copy from another device is merged.

Settings → **Your devices** combines two (or more) of the user's own computers over the
local network. Both switches are off until the user turns them on, and each asks first
(an `askConfirm()` dialog that says exactly what is sent). Everything lives in
`dashboard.py`'s Devices section.

- **Share** starts a *second* `Server` on `0.0.0.0:7879` (`share.port` in `.peers.json`)
  with `PeerHandler`, which answers ONE route, `GET /api/peer/export`, and only with
  `Authorization: Bearer <pairing code>` (`hmac.compare_digest`; a wrong code waits 1s).
  The main dashboard never leaves `127.0.0.1`. Don't bind it to the network instead: it
  has no auth, and `/api/update`, `/api/settings` and `/api/cache` would be exposed.
- **An export carries only this machine's own aggregates** (`_state["files"]`), never
  the copies it pulled. That is what lets two devices connect both ways without counting
  each other twice. Each aggregate passes through `_export_agg`, a whitelist: no parser
  resume state, no `cwd`, no MCP/skill setup. Replay's please/thank-you counts
  (`courtesy`, per-day numbers only) are in it, so a Replay covers every paired device. So is
  `replay_repo` (`{slug, license}`, per log or per session) for a folder that is a public,
  licensed GitHub repository by the answers this device kept: the folder itself stays here,
  and the export never asks GitHub (docs/replay.md, "Open source on every device"). `ide` and `activity_of()` are resolved on
  the exporting side, because Codex's editor lookup reads that machine's editor storage.
  The body is gzip'd JSON with an ETag (`_gen`, bumped by any refresh that changed
  something), so an unchanged pull is a 304. **"Changed" is where the parse stopped
  (`_parse_mark`: size, mtime, offset), not whether `update_file` returned a new dict.**
  An appended Claude/Codex/Copilot log is parsed in place and comes back as the same
  object, so the identity check alone never saw a running session grow: the ETag stayed
  put and the other device showed the snapshot from when it connected (16.1M there,
  22.3M on the machine itself). The same check decides when the cache is saved: a log
  that only grew is saved at most every `CACHE_SAVE_EVERY` (300s), since a restart
  re-reads it from the saved offset anyway.
- **Connect** pulls every `PEER_PULL_EVERY` (60s) seconds (`peer_puller`) and saves the
  copy to `.peers/<device id>.json` (0600). While the other machine sleeps, the copy still
  shows, along with the error explaining why it couldn't be reached. An export or saved
  copy with an incompatible `CACHE_VERSION` is refused with "update both". The
  version-59 reader explicitly accepts versions 52–58, whose missing optional
  precision/attribution/compaction/pricing fields retain the older detail limits; other
  versions are refused.
- **Replay can reach devices another way too** (`dashboard.REPLAY_SOURCES`, see
  [docs/replay.md](../replay.md), "Devices reached another way"). A source's copy of the
  same logs as a paired device's mirror is compared by conversation fingerprints: the one
  covering later days counts, never both.
- `build_payload` adds the copies to its file loop as `peer:<id>:<path>` with
  `agg["_device"]`, keys everything by device the way it already does by IDE, and prices
  them with THIS machine's `PRICING`. Setup data (MCP inventory and calls, installed-skill
  use, instruction-file cwds, OpenClaw's undecoded count) is skipped for remote copies.
  A consumer of that setup data must judge only this machine's usage against this machine's
  files: another device has its own files, which never leave it.
- The client's `passDev()` filter and the "on all devices" phrase (`#qDev`) appear only
  when `RAW.devices` has more than one entry. A single-device install looks exactly as
  it did before.
- Overview adds one **By device** horizontal bar chart when multiple devices are
  present. It uses filtered records and the global measure, literal device labels,
  the existing neutral bar colour, and a table twin.
- No encryption: the pairing code keeps others on the Wi-Fi from *reading* the export,
  not from sniffing it. The UI says so.
- **The address shown under Share is every address ranked, not the route to the
  internet.** A VPN takes that route over: on Windows with 1.1.1.1's WARP on, it answered
  `172.16.0.2`, which nothing on the Wi-Fi can reach, so connecting from the Mac always
  failed. `_lan_addrs()` gathers the route's address plus every adapter's
  (`gethostbyname_ex`), then shows 192.168/16 and 10/8 first, and 172.16/12 and 100.64/10
  (VPNs, WSL, Docker, Tailscale) only when there's nothing better.
- **A connection survives a new IP.** Every authorized answer carries
  `X-AgentTelemetry-Addrs`, the sharer's current addresses. They're saved as the peer's
  `alts`, and `_pull_any` tries `last_addr`, then the typed `addr`, then those.
  `_reach()` probes each with a 5s connect first (the pull itself allows 30s for a big
  export), so a dead address fails fast, and it names the cause: a name that didn't
  resolve, a refused port, or silence.
- **A restored computer** (`import_restored_copy`) is a lost computer's history from a
  backup of its export, the same document `/api/peer/export` serves (Pro's cloud backup
  stores one, encrypted). It is a peer with `restored` (when) and no address: never
  pulled, so it stays as backed up, and Your devices offers only Remove (the disconnect
  action). It is refused for this computer's own id and for a connected device. A
  migrated home folder can bring the old computer's logs along, so in `_peer_items()` a
  restored copy's conversation yields to this machine's own (`_portable_id`: the tool and
  the UUID in the log's file name, as Replay's fingerprints); a paired device's logs are
  its own and are never compared. Store sessions (OpenCode, Hermes, OpenClaw) and Claude
  subagent logs have no such id and are not compared.
- The device name goes in `X-AgentTelemetry-Device` URL-quoted. A header is Latin-1, and
  "Uttam’s MacBook Air" is not; unquoted, every connection attempt failed.
