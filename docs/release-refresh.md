# Refreshing the 2.0.0 downloads

The original public `v2.0.0` tag stays intact. Refreshed native downloads can be built
from a reviewed, clean descendant commit using **Build release downloads** with
`tag=v2.0.0` and `source_commit=<full 40-character SHA>`. Omitting `source_commit`
still builds the original tagged source. A branch name, abbreviated SHA, unrelated
commit or modified source checkout is refused.

The workflow builds and tests both macOS architectures and the Windows x64
installer. It uploads candidate artifacts only. Review checks, installation/runtime
results and the candidate source before explicitly publishing assets.

Before replacing public assets, preserve the previous release notes and downloads.
Publish the new SHA-256 checksums and a build manifest recording the exact source
commit, original tag commit, workflow run and archive digests. Attach a source bundle
from that commit: GitHub's automatic source archives still represent the unchanged
original tag. Explain this distinction in the release notes.

The dashboard and native application remain **2.0.0**. PyPI's immutable archives use
the distribution revision **2.0.0.post1**; the Marketplace extension uses **2.0.1**.
Neither revision changes the application version or requires rebuilding the durable
ledger. Retain archived history and make a safety backup before local upgrades.

## Beta releases

A beta of the next version is tagged `v<version>-beta.<n>` (for example `v2.2.0-beta.1`) on `beta`,
built with **Build release downloads** using that tag, and published on GitHub as a **pre-release**,
never as the latest release. The files in the repository keep the plain version (`2.2.0`); the tag
carries the beta number, and the installer and DMG report it. Release notes inside the apps ignore
pre-releases, so a stable install is never offered a beta, and a beta build shows no release-notes
prompt. The stable `v<version>` tag is cut from `main` after `beta` is merged into it.

The editor extension's betas go to the Marketplace and Open VSX as **pre-releases** under their own
plain numbers, because both accept only `major.minor.patch` and a pre-release cannot reuse a number a
release will need: the 2.2.0 betas are extension **2.1.1**, 2.1.2, …, published with
`vsce publish --pre-release` and `ovsx publish --pre-release`, and the stable release is extension
**2.2.0**, which is higher, so beta testers move to it automatically. People opt in with "Switch to
Pre-Release Version". The bundled backend reports the app version (`pyproject.toml`), not the
extension's; `BUILD-INFO.json` records both.

From 2.2.1 the owner numbers the extension's pre-release with the app version: the 2.2.1 betas ship extension
**2.2.1** as a pre-release. A version can be published only once, so the stable extension that follows must be higher
(2.2.2 or later), even if the app itself is released as 2.2.1.

Open VSX also has extension **2.2.2**, a pre-release of the 2.2.1 code. The app moved to **2.2.2** on `beta` with no
open-source release, so AgentTelemetry Pro 2.2.2 (which must match the open-source version it is built on) could ship;
the extension stays 2.2.1 meanwhile. Pro's build accepts an extension at or below the app version, so the next
extension (2.2.3 or later) needs the app at 2.2.3 or later too: the next open-source release is 2.2.3, not 2.2.2.

The 2.2.3 betas (`v2.2.3-beta.<n>`) ship the app and the extension as **2.2.3** together, the extension as a
pre-release on both stores (packaged with `vsce package --pre-release`, because `ovsx publish --pre-release` ignores the
flag for a VSIX that was packaged without it). The stable extension that follows must be 2.2.4 or later.

The 2.2.4 betas (`v2.2.4-beta.<n>`) do the same with **2.2.4**. The stable extension that follows must be 2.2.5 or
later.

**2.3.0** is the stable release of the 2.2.1–2.2.4 betas: app, extension (a regular release on both stores, packaged
without `--pre-release`) and PyPI package all 2.3.0. Betas after it start at 2.3.1.

The 2.3.1 betas (`v2.3.1-beta.<n>`) ship the app and the extension as **2.3.1**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.2 or later.

The 2.3.2 betas (`v2.3.2-beta.<n>`) ship the app and the extension as **2.3.2**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.3 or later.

The 2.3.3 betas (`v2.3.3-beta.<n>`) ship the app and the extension as **2.3.3**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.4 or later.

The app moved to **2.3.4** on `beta` with no open-source release (nothing in the free app changed since 2.3.3 beta 1),
so AgentTelemetry Pro 2.3.4, which must match the open-source version it is built on, can ship. The extension followed
as a **2.3.4** pre-release on both stores (the same code, its version in step with the app). The stable extension that
follows, and the next open-source release, must be 2.3.5 or later.

The 2.3.5 betas (`v2.3.5-beta.<n>`) ship the app and the extension as **2.3.5**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.6 or later.

The 2.3.6 betas (`v2.3.6-beta.<n>`) ship the app and the extension as **2.3.6**, the extension as a pre-release on
both stores. Nothing in the free app changed since 2.3.5 beta 1: the release keeps its version in step with
AgentTelemetry Pro 2.3.6. The stable extension that follows must be 2.3.7 or later.

The 2.3.7 betas (`v2.3.7-beta.<n>`) ship the app and the extension as **2.3.7**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.8 or later.

The 2.3.8 betas (`v2.3.8-beta.<n>`) ship the app and the extension as **2.3.8**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.9 or later.

The 2.3.9 betas (`v2.3.9-beta.<n>`) ship the app and the extension as **2.3.9**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.10 or later.

The 2.3.10 betas (`v2.3.10-beta.<n>`) ship the app and the extension as **2.3.10**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.11 or later.

The 2.3.11 betas (`v2.3.11-beta.<n>`) ship the app and the extension as **2.3.11**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.12 or later.

The 2.3.12 betas (`v2.3.12-beta.<n>`) ship the app and the extension as **2.3.12**, the extension as a pre-release on
both stores. The stable extension that follows must be 2.3.13 or later.

The 2.3.13 betas (`v2.3.13-beta.<n>`) use extension **2.3.13** as a pre-release.
The next stable extension must be 2.3.14 or later.

The 2.3.14 betas (`v2.3.14-beta.<n>`) use extension **2.3.14** as a pre-release.
The next stable extension must be 2.3.15 or later.

**2.4.0** is the stable release of the 2.3.1–2.3.14 betas, built from the 2.3.14 code: app, extension (a regular release
on both stores, packaged without `--pre-release`) and PyPI package all 2.4.0. Betas after it start at 2.4.1, so the next
extension, stable or pre-release, must be 2.4.1 or later.

The 2.4.1 betas (`v2.4.1-beta.<n>`) use extension **2.4.1** as a pre-release.
The next extension, stable or pre-release, must be 2.4.2 or later.

The 2.4.2 betas (`v2.4.2-beta.<n>`) use extension **2.4.2** as a pre-release.
The next extension, stable or pre-release, must be 2.4.3 or later.

The 2.4.3 betas (`v2.4.3-beta.<n>`) use extension **2.4.3** as a pre-release.
The next extension, stable or pre-release, must be 2.4.4 or later.

The 2.4.4 betas (`v2.4.4-beta.<n>`) use extension **2.4.4** as a pre-release.
The next extension, stable or pre-release, must be 2.4.5 or later.

The 2.4.5 betas (`v2.4.5-beta.<n>`) use extension **2.4.5** as a pre-release.
The next extension, stable or pre-release, must be 2.4.6 or later.
