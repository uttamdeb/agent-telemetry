import AppKit
import SwiftUI

struct DashboardWindow: View {
    @ObservedObject var backend: BackendController
    @ObservedObject var settings: AppSettings

    var body: some View {
        Group {
            if backend.isReady {
                DashboardWebView(
                    url: backend.lastDashboardURL ?? backend.dashboardURL,
                    onNavigate: { backend.lastDashboardURL = $0 }
                )
            } else {
                VStack(spacing: 10) {
                    Image(systemName: backend.status.symbol)
                        .font(.system(size: 25))
                        .foregroundStyle(.secondary)
                    Text(backend.status.title)
                        .font(.headline)
                    if let message = backend.status.message {
                        Text(message)
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                    }
                    Button("Start monitoring") { backend.start() }
                        .buttonStyle(.borderedProminent)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(minWidth: 760, minHeight: 560)
        .background {
            if DashboardWebView.glassAllowed {
                GlassBackground().ignoresSafeArea()
            } else {
                Color(nsColor: .windowBackgroundColor)
            }
        }
        .background(GlassWindowHook(enabled: DashboardWebView.glassAllowed))
    }
}

/// The dashboard window's backdrop: the behind-window material the menu-bar popover is made of, so the desktop
/// shows through, blurred. It stays lit while the window is in the background instead of turning flat grey.
/// Its light or dark look follows the window's appearance, which the page's theme sets (DashboardWebView).
struct GlassBackground: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = .popover
        view.blendingMode = .behindWindow
        view.state = .active
        return view
    }

    func updateNSView(_ view: NSVisualEffectView, context: Context) {}
}

/// Lets the material run under the title bar too: a transparent title bar over full-size content. SwiftUI keeps the
/// page below the title bar (its safe area); only the backdrop goes underneath.
struct GlassWindowHook: NSViewRepresentable {
    let enabled: Bool

    func makeNSView(context: Context) -> NSView {
        let view = HookView()
        view.enabled = enabled
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {}

    private final class HookView: NSView {
        var enabled = false

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            guard enabled, let window else { return }
            window.titlebarAppearsTransparent = true
            window.styleMask.insert(.fullSizeContentView)
        }
    }
}
