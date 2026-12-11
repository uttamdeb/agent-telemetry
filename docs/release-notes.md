# Release notes and update checks

Release notes are fetched from GitHub only after a user clicks **Check for updates**.
The dashboard does not contact GitHub during startup or background refresh. It keeps
bounded release metadata in the private `AgentTelemetryNative/release-notes.json`
preferences file, separate from the usage ledger and its backups. `GET /api/release-notes`
reads that cache offline.

The first open records the current stable application version as the installation's
baseline. That avoids presenting an old release as a fresh upgrade when the feature is
first introduced. Each canonical application path has its own baseline, so a separately
located `uvx` or versioned install can be treated as a new installation. A later stable
version can be claimed for display once. The UI
acknowledges the claim only after the notes are shown; if display fails or the page
closes first, the short claim expires and a later open can retry. Refreshing assets or
reinstalling the same version does not create another popup. If notes were not cached
before an upgrade, the popup's **Load notes** action explicitly contacts GitHub; until
then the offline view can show that notes are unavailable.

The API's read route is origin-checked and loopback-only. Its JSON write route uses the
same-origin CSRF guard and accepts only the `claim`, `shown`, explicit `check` and
`channel` actions. A `check` fetches GitHub's latest published stable release and the
exact tag matching the running version, and on the beta channel also the ten most recent
releases, all with bounded response sizes and timeouts. The latest stable notes are
cached for offline display after a version upgrade. Release text is treated as text by
the UI; the dashboard does not interpret it as HTML.

GitHub's API answers 60 requests an hour per network without signing in, shared by every
device and program on that network, so a check can find none left. When the API refuses
(403 or 429), the rest of that check reads github.com's own pages, which that limit doesn't
count: the latest stable release from where `/releases/latest` redirects, the ten most
recent releases from the `releases.atom` feed, and each release's notes from the
`docs/releases/vX.Y.Z.md` file at its tag on `raw.githubusercontent.com` (the file the
release text is published from). Only links to this repository's own release tags count;
a feed with a DOCTYPE is refused. What these pages say is shown, never stored: the next
check asks the API again. Notes that can't be read leave the release offered with its notes
unavailable, or keep the saved copy of the same release. If the pages fail too, the check
reports the rate limit and keeps what was saved.

## Update channel

Settings › **Updates** picks **Stable** or **Beta** for every packaged AgentTelemetry on
this machine (`POST /api/release-notes` with `{"action":"channel","channel":…}`; it saves
`AgentTelemetryNative/update-channel.json` and contacts nothing). A check then offers:

- **Stable:** the latest stable release, when it is newer than this copy. A beta of the
  same number counts as older (2.3.7-beta.1 < 2.3.7).
- **Beta:** the newest published release of either kind among the ten most recent (a
  draft never), so a stable release newer than every beta still wins.

Until the user picks one, a copy follows **Beta** when it is a beta build (its version ends
in `-beta.N`) or is newer than the latest stable release (the editor's backend and the
Python package report a bare version, beta or not), and
**Stable** otherwise. On Stable, a beta newer than the latest stable release stays until a
newer stable one is out: an older version is never offered, because an older app reads a
newer ledger as an unknown version and keeps only its archived sessions, dropping the
usage it retained from live logs.

Betas are offered, never stored: `release-notes.json` keeps only stable releases, the shape
older versions validate, so going back to an older copy never finds its notes file
unreadable. A git checkout has no channel: its update follows its branch.

The existing Git update flow remains available to source checkouts. It fast-forwards
only when local edits and unpublished commits do not block the update, preserves the
ledger before applying, and restarts after saving. Packaged macOS and Windows copies
check release metadata the same way. When the app is open and can replace itself, the footer
offers **Update to vX**: the dashboard downloads that release's file for this computer from
GitHub, keeps it only when its size and SHA-256 match the release's `SHA256SUMS.txt` (and
GitHub's own digest), and the app installs it and opens again. When GitHub's API refuses
the release lookup for its rate limit, the file and `SHA256SUMS.txt` are found at their
download addresses instead, and the size comes from the download host. Otherwise, or when anything
fails, the footer links the official
[GitHub Releases page](https://github.com/uttamdeb/agent-telemetry/releases) (the offered
release's own page) for a manual download.
Release notes do not change the ledger schema, clear archived history, or require a
cache rebuild.
