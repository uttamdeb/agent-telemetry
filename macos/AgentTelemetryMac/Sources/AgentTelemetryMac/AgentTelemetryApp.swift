import AppKit
import SwiftUI

@main
@MainActor
struct AgentTelemetryApp: App {
    @Environment(\.openWindow) private var openWindow
    @StateObject private var settings: AppSettings
    @StateObject private var backend: BackendController
    @StateObject private var localServers = LocalServerMonitor()
    @StateObject private var recentActivity = NativeActivityMonitor()
    @StateObject private var menuBarPopover = MenuBarPopoverController()
    @StateObject private var nativeControl = NativeControl()

    init() {
        let settings = AppSettings()
        let backend = BackendController(settings: settings)
        _settings = StateObject(wrappedValue: settings)
        _backend = StateObject(wrappedValue: backend)
        // An update reopens the app with --resume-monitoring when monitoring was on before it (SelfUpdate).
        if settings.startMonitoringAutomatically || CommandLine.arguments.contains(SelfUpdate.resumeArgument) {
            Task { @MainActor in backend.start() }
        }
    }

    var body: some Scene {
        let _ = menuBarPopover.install(
            backend: backend,
            settings: settings,
            localServers: localServers,
            recentActivity: recentActivity,
            openDashboard: { openDashboard() },
            openLocalServers: { openDashboard(view: "local-servers") },
            openRecentSessions: { openDashboard(view: "sessions", range: "7d") },
            quit: { quit() }
        )
        let _ = nativeControl.start(quit: { quit() }, monitoring: { backend.isReady },
                                    owned: { backend.ownsDashboard })

        WindowGroup("AgentTelemetry", id: "dashboard") {
            DashboardWindow(backend: backend, settings: settings)
                .onAppear {
                    if nativeControl.requestedFromDashboard { backend.start() }
                }
        }
    }

    private func openDashboard(view: String? = nil, range: String? = nil) {
        if let view {
            backend.lastDashboardURL = dashboardURLSelecting(
                view: view,
                range: range,
                from: backend.lastDashboardURL ?? backend.dashboardURL
            )
        }
        // The window opens at once: while the service starts, it shows the starting page and its progress, and the
        // dashboard follows by itself. Nobody has to wait on an empty screen or press anything.
        openWindow(id: "dashboard")
        NSApp.activate(ignoringOtherApps: true)
        backend.start()
    }

    private func quit() {
        backend.stop {
            nativeControl.finish()
            NSApp.terminate(nil)
        }
    }

}
