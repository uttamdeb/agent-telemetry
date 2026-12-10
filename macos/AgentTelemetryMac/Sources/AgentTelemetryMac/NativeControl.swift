import Foundation

/// Local files let the web Settings switch observe and close an installed app,
/// including one the user opened from Finder. They never carry usage or codes.
@MainActor
final class NativeControl: ObservableObject {
    private var task: Task<Void, Never>?
    private var generation: String?
    private let root: URL
    let requestedFromDashboard: Bool

    init(root: URL? = nil, generation: String? = nil) {
        self.root = root ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("AgentTelemetryNative", isDirectory: true)
        let arguments = ProcessInfo.processInfo.arguments
        if let generation {
            self.generation = generation
            requestedFromDashboard = true
        } else if let index = arguments.firstIndex(of: "--native-generation"), arguments.indices.contains(index + 1) {
            self.generation = arguments[index + 1]
            requestedFromDashboard = true
        } else {
            requestedFromDashboard = false
        }
    }

    /// `monitoring` says whether this app's service is running, so an update reopens with monitoring on again.
    /// `owned` says whether the dashboard on the port is the one this app started: only that one stops when the app
    /// quits for an update, so a request while another dashboard serves the page is refused, as on Windows.
    func start(quit: @escaping () -> Void, monitoring: @escaping () -> Bool = { false },
               owned: @escaping () -> Bool = { false }) {
        guard task == nil else { return }
        do {
            try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true,
                                                     attributes: [.posixPermissions: 0o700])
            if Bundle.main.bundleURL.pathExtension == "app" {
                let path = Bundle.main.bundleURL.path
                try write("native-install.json", ["platform": "darwin", "entry": path,
                    "command": ["/usr/bin/open", "-a", path, "--args"],
                    "version": Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "development"])
            }
            if generation == nil {
                generation = UUID().uuidString
                try write("native-control.json", ["enabled": true, "generation": generation!])
            }
            // One-click updates (app_update.py): only a copy that can replace itself offers them.
            if SelfUpdate.canReplace() {
                try write(Self.updateSupport, ["generation": generation!])
            }
            // A swap helper that gave up left a result file: report it now, so the page stops waiting.
            if let result = read(SelfUpdate.updateResult), result["state"] as? String == "failed" {
                try? FileManager.default.removeItem(at: root.appendingPathComponent(SelfUpdate.updateResult))
                reportUpdate(generation!, failed: SelfUpdate.updateFailedMessage)
            }
        } catch {
            // A broken control directory must not pretend the app can be managed.
            quit()
            return
        }
        task = Task { [weak self] in
            guard let self else { return }
            var closing = false
            while !Task.isCancelled {
                guard let generation = self.generation,
                      let control = self.read("native-control.json"),
                      control["generation"] as? String == generation else {
                    quit()
                    return
                }
                if control["enabled"] as? Bool != true && !closing {
                    closing = true
                    quit()
                    if Task.isCancelled { return }
                }
                do {
                    // A slow owned shutdown must keep reporting Closing until
                    // its ledger is saved; otherwise web launch could race it.
                    try self.write("native-status.json", ["generation": generation,
                        "pid": ProcessInfo.processInfo.processIdentifier,
                        "time": Date().timeIntervalSince1970])
                } catch {
                    quit()
                    return
                }
                if !closing && !self.updating, let request = self.takeUpdateRequest(generation) {
                    if owned() {
                        self.install(request, generation: generation, resumeMonitoring: monitoring(), quit: quit)
                    } else {
                        // That dashboard would keep running, at its old version, under the new app.
                        self.reportUpdate(generation, failed: SelfUpdate.Failure.notOwned.message)
                    }
                }
                // A quit that hangs keeps this app alive past the swap helper's wait: its give-up is reported now,
                // not at the next start, so the page stops waiting.
                if self.updating, let result = self.read(SelfUpdate.updateResult), result["state"] as? String == "failed" {
                    try? FileManager.default.removeItem(at: self.root.appendingPathComponent(SelfUpdate.updateResult))
                    self.reportUpdate(generation, failed: SelfUpdate.updateFailedMessage)
                    self.updating = false
                }
                try? await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
    }

    func finish() {
        task?.cancel()
        guard let generation, let control = read("native-control.json"),
              control["generation"] as? String == generation else { return }
        do {
            try write("native-control.json", ["enabled": false, "generation": generation])
            try write("native-status.json", [:])
        } catch {
            // Its last heartbeat will expire even if the disk stopped being writable.
            fputs("[native] Could not clear native app status\n", stderr)
        }
    }

    // One-click updates: the service leaves a checked download in native-update.json for this generation; the app
    // checks it again, hands it to the swap helper and quits. What happened goes back in native-update-status.json.
    static let updateSupport = "native-update-support.json"
    static let updateRequest = "native-update.json"
    static let updateStatus = "native-update-status.json"
    private var updating = false

    /// The request meant for this generation, once (the file is removed); nil when there is none or it doesn't check out.
    func takeUpdateRequest(_ generation: String) -> SelfUpdate.Request? {
        guard let value = read(Self.updateRequest), value["generation"] as? String == generation else { return nil }
        do {
            try FileManager.default.removeItem(at: root.appendingPathComponent(Self.updateRequest))
        } catch {
            return nil
        }
        guard let request = SelfUpdate.request(from: value, updates: root.appendingPathComponent("updates",
                                                                                                  isDirectory: true)) else {
            reportUpdate(generation, failed: SelfUpdate.Failure.invalidImage.message)
            return nil
        }
        return request
    }

    private func install(_ request: SelfUpdate.Request, generation: String, resumeMonitoring: Bool,
                         quit: @escaping () -> Void) {
        updating = true
        let control = self
        Task.detached(priority: .userInitiated) {
            let result: Result<SelfUpdate.Prepared, SelfUpdate.Failure>
            do {
                result = .success(try SelfUpdate.prepare(request))
            } catch let failure as SelfUpdate.Failure {
                result = .failure(failure)
            } catch {
                result = .failure(.failed)
            }
            await control.finishInstall(result, generation: generation, resumeMonitoring: resumeMonitoring, quit: quit)
        }
    }

    private func finishInstall(_ result: Result<SelfUpdate.Prepared, SelfUpdate.Failure>, generation: String,
                               resumeMonitoring: Bool, quit: @escaping () -> Void) {
        switch result {
        case .success(let prepared):
            do {
                try SelfUpdate.handOver(prepared, resumeMonitoring: resumeMonitoring, support: root)
            } catch {
                reportUpdate(generation, failed: SelfUpdate.Failure.failed.message)
                updating = false
                return
            }
            reportUpdate(generation, failed: nil)
            quit()
        case .failure(let failure):
            fputs("[update] the downloaded update was not installed\n", stderr)
            reportUpdate(generation, failed: failure.message)
            updating = false
        }
    }

    private func reportUpdate(_ generation: String, failed message: String?) {
        var status: [String: Any] = ["generation": generation, "state": message == nil ? "installing" : "failed",
                                     "time": Date().timeIntervalSince1970]
        status["error"] = message ?? NSNull()
        try? write(Self.updateStatus, status)
    }

    private func read(_ name: String) -> [String: Any]? {
        guard let data = try? Data(contentsOf: root.appendingPathComponent(name)) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }

    private func write(_ name: String, _ value: [String: Any]) throws {
        let url = root.appendingPathComponent(name)
        try JSONSerialization.data(withJSONObject: value).write(to: url, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
    }
}
