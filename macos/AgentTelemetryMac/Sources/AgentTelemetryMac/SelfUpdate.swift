import CryptoKit
import Foundation

/// One-click updates, the app half (the service half is app_update.py). The dashboard service has downloaded the
/// release the user's own check offered and checked its size and SHA-256 against the release's checksums. Here the
/// app checks it again: the file's SHA-256, then, inside the disk image, an app with this app's bundle identifier,
/// the offered version and a valid code signature. It copies that app beside itself and starts a small helper that
/// waits for this app to quit, swaps the two and opens the new version. If anything fails nothing is replaced, and
/// the page offers the release page instead.
/// The codesign check is an integrity check only: this app is ad-hoc signed, so the signature proves the bundle
/// was not altered after it was signed, not who signed it. The SHA-256 from the verified release is what binds the file.
enum SelfUpdate {
    /// Passed to the new version when monitoring was on, so it starts monitoring again by itself.
    static let resumeArgument = "--resume-monitoring"
    /// Left by the swap helper when it gives up or fails; the next app start reads it and reports "failed".
    static let updateResult = "native-update-result.json"
    static let updateFailedMessage = Failure.failed.message

    struct Request: Equatable {
        let image: URL
        let sha256: String
        let tag: String
    }

    struct Prepared {
        let target: URL
        let staged: URL
    }

    enum Failure: Error, Equatable {
        case notReplaceable
        case notOwned
        case invalidImage
        case failed

        /// What the page shows. Static: never a path or a tool's output.
        var message: String {
            switch self {
            case .notReplaceable:
                return "This copy of the app can't replace itself here. Use the release page."
            case .notOwned:
                // The same words as the Windows app's refusal (windows/self_update.py NOT_OWNED).
                return "Another AgentTelemetry dashboard is running outside the app, so nothing was changed. "
                    + "Quit it, then try again."
            case .invalidImage:
                return "The downloaded update didn't check out, so nothing was changed. Use the release page."
            case .failed:
                return "The update couldn't be installed, so nothing was changed. Try again, or use the release page."
            }
        }
    }

    /// Whether this copy can replace itself: a real .app (not run from a translocated or read-only place) whose
    /// folder and bundle this user can write.
    static func canReplace(bundle: Bundle = .main) -> Bool {
        let target = bundle.bundleURL.standardizedFileURL.resolvingSymlinksInPath()
        let fileManager = FileManager.default
        return target.pathExtension == "app" && bundle.bundleIdentifier != nil
            && !target.path.contains("/AppTranslocation/")
            && fileManager.isWritableFile(atPath: target.deletingLastPathComponent().path)
            && fileManager.isWritableFile(atPath: target.path)
    }

    /// The service's request (native-update.json), checked: a disk image the service saved in `updates` under the
    /// release's own name for this tag, a SHA-256 and a release tag. Nil for anything else.
    static func request(from value: [String: Any], updates: URL) -> Request? {
        guard let path = value["path"] as? String, let sha256 = value["sha256"] as? String,
              let tag = value["tag"] as? String, isTag(tag),
              sha256.count == 64, sha256.allSatisfy({ "0123456789abcdef".contains($0) }),
              path.hasPrefix("/") else { return nil }
        let image = URL(fileURLWithPath: path).standardizedFileURL
        let version = String(tag.dropFirst())
        let names = ["arm64", "x86_64"].map { "AgentTelemetry-\(version)-macos-\($0).dmg" }
        guard image.deletingLastPathComponent().path == updates.standardizedFileURL.path,
              names.contains(image.lastPathComponent) else { return nil }
        return Request(image: image, sha256: sha256, tag: tag)
    }

    /// v1.2.3 or v1.2.3-beta.4, as the service validates them.
    static func isTag(_ tag: String) -> Bool {
        tag.range(of: #"^v[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(-beta\.[1-9][0-9]{0,8})?$"#,
                  options: .regularExpression) != nil
    }

    /// The app in the image is the offered release: its build was made from the tag (or, for rebuilt assets, a
    /// commit after it, as `git describe` names it) and its marketing version is the tag's.
    static func versionMatches(build: String?, short: String?, tag: String) -> Bool {
        guard isTag(tag), let build, let short else { return false }
        let release = String(tag.dropFirst())
        let marketing = release.split(separator: "-", maxSplits: 1).first.map(String.init)
        let escaped = NSRegularExpression.escapedPattern(for: tag)
        return short == marketing
            && build.range(of: "^\(escaped)(-[0-9]+-g[0-9a-f]{4,40})?$", options: .regularExpression) != nil
    }

    /// The file's SHA-256 (lowercase hex), read in chunks; nil when it can't be read.
    static func sha256(of url: URL) -> String? {
        guard let handle = try? FileHandle(forReadingFrom: url) else { return nil }
        defer { try? handle.close() }
        var hasher = SHA256()
        do {
            // nil or empty at the end of the file; a read error throws.
            while let chunk = try handle.read(upToCount: 1 << 20), !chunk.isEmpty {
                hasher.update(data: chunk)
            }
        } catch {
            return nil
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    /// Checks the image and copies its app next to the running app. Runs tools and waits for them, so call it off
    /// the main thread.
    static func prepare(_ request: Request, bundle: Bundle = .main) throws -> Prepared {
        guard canReplace(bundle: bundle), let identifier = bundle.bundleIdentifier else {
            throw Failure.notReplaceable
        }
        let target = bundle.bundleURL.standardizedFileURL.resolvingSymlinksInPath()
        let parent = target.deletingLastPathComponent()
        let fileManager = FileManager.default
        guard (try? request.image.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true,
              sha256(of: request.image) == request.sha256 else { throw Failure.invalidImage }

        let mount = fileManager.temporaryDirectory.appendingPathComponent("at-update-\(UUID().uuidString)")
        try fileManager.createDirectory(at: mount, withIntermediateDirectories: false,
                                        attributes: [.posixPermissions: 0o700])
        defer { try? fileManager.removeItem(at: mount) }
        guard run("/usr/bin/hdiutil", ["attach", request.image.path, "-nobrowse", "-readonly", "-noautoopen",
                                        "-mountpoint", mount.path]) else { throw Failure.invalidImage }
        defer { _ = run("/usr/bin/hdiutil", ["detach", mount.path, "-force"]) }

        let source = mount.appendingPathComponent(target.lastPathComponent)
        guard let candidate = Bundle(url: source), candidate.bundleIdentifier == identifier,
              versionMatches(build: candidate.object(forInfoDictionaryKey: "AgentTelemetryBuildVersion") as? String,
                             short: candidate.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
                             tag: request.tag),
              run("/usr/bin/codesign", ["--verify", "--deep", "--strict", source.path]) else {
            throw Failure.invalidImage
        }

        let staged = parent.appendingPathComponent(".\(target.lastPathComponent).update-\(UUID().uuidString)")
        guard run("/usr/bin/ditto", [source.path, staged.path]) else {
            try? fileManager.removeItem(at: staged)
            throw Failure.failed
        }
        // Verify the staged copy before it can ever replace the running app: ditto could have copied a torn bundle.
        guard let stagedBundle = Bundle(url: staged), stagedBundle.bundleIdentifier == identifier,
              versionMatches(build: stagedBundle.object(forInfoDictionaryKey: "AgentTelemetryBuildVersion") as? String,
                             short: stagedBundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
                             tag: request.tag),
              run("/usr/bin/codesign", ["--verify", "--deep", "--strict", staged.path]) else {
            try? fileManager.removeItem(at: staged)
            throw Failure.invalidImage
        }
        return Prepared(target: target, staged: staged)
    }

    /// Starts the helper that swaps the apps once this process has exited and opens the new one. The caller quits the
    /// app next, through the normal path (its own service saves and stops first). The helper gets the support
    /// folder so a give-up leaves a result file the next start reports, instead of the page waiting in vain.
    static func handOver(_ prepared: Prepared, resumeMonitoring: Bool, support: URL) throws {
        let fileManager = FileManager.default
        let script = fileManager.temporaryDirectory.appendingPathComponent("at-update-\(UUID().uuidString).sh")
        let backup = prepared.target.deletingLastPathComponent()
            .appendingPathComponent(".\(prepared.target.lastPathComponent).previous-\(UUID().uuidString)")
        do {
            try swapScript.write(to: script, atomically: true, encoding: .utf8)
            try fileManager.setAttributes([.posixPermissions: 0o700], ofItemAtPath: script.path)
            let helper = Process()
            helper.executableURL = URL(fileURLWithPath: "/bin/sh")
            helper.arguments = [script.path, String(ProcessInfo.processInfo.processIdentifier),
                                prepared.target.path, prepared.staged.path, backup.path,
                                resumeMonitoring ? "1" : "0", support.path]
            helper.standardInput = FileHandle.nullDevice
            helper.standardOutput = FileHandle.nullDevice
            helper.standardError = FileHandle.nullDevice
            try helper.run()
        } catch {
            try? fileManager.removeItem(at: prepared.staged)
            try? fileManager.removeItem(at: script)
            throw Failure.failed
        }
    }

    /// Waits (up to ten minutes) for the app to exit, moves it aside, moves the new copy into its place and opens it.
    /// The backup stays until the new app has opened successfully; a failed move or open puts the old app back
    /// and opens it. A give-up or failure leaves a small result file for the next start to report.
    static let swapScript = """
    #!/bin/sh
    pid=$1 target=$2 staged=$3 backup=$4 resume=$5 support=$6
    result() { printf '%s' '{"state":"failed"}' > "$support/native-update-result.json"; }
    open_app() {
      if [ "$resume" = 1 ]; then open "$target" --args \(resumeArgument); else open "$target"; fi
    }
    n=0
    while kill -0 "$pid" 2>/dev/null; do
      n=$((n + 1))
      if [ "$n" -gt 6000 ]; then rm -rf "$staged"; result; rm -f "$0"; exit 1; fi
      sleep 0.1
    done
    opened=1
    if mv "$target" "$backup"; then
      if mv "$staged" "$target"; then
        if open_app; then
          rm -rf "$backup"
        else
          # Put the old app back; if a move fails, keep both copies rather than leave the path empty.
          if mv "$target" "$staged"; then
            if mv "$backup" "$target"; then rm -rf "$staged"; else mv "$staged" "$target"; fi
          fi
          opened=0
          open_app || true
        fi
      else
        # The backup is deleted only once the old app is back in place.
        if mv "$backup" "$target"; then rm -rf "$staged"; fi
        opened=0
        open_app || true
      fi
    else
      rm -rf "$staged"; opened=0
      open_app || true
    fi
    if [ "$opened" != 1 ]; then result; fi
    rm -f "$0"
    """

    @discardableResult
    private static func run(_ tool: String, _ arguments: [String]) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: tool)
        process.arguments = arguments
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            return false
        }
        process.waitUntilExit()
        return process.terminationReason == .exit && process.terminationStatus == 0
    }
}
