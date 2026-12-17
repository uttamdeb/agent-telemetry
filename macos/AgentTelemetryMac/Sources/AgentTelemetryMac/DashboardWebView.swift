import AppKit
import SwiftUI
import WebKit

struct DashboardWebView: NSViewRepresentable {
    let url: URL
    var onNavigate: ((URL) -> Void)? = nil

    private var pageURL: URL {
        guard var components = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return url }
        var items = components.queryItems ?? []
        items.removeAll { $0.name == "nativeApp" || $0.name == "nativePollSeconds" }
        items.append(URLQueryItem(name: "nativeApp", value: "1"))
        components.queryItems = items
        return components.url ?? url
    }

    func makeCoordinator() -> Coordinator { Coordinator(origin: url, page: pageURL, onNavigate: onNavigate) }

    /// The window paints a translucent material (DashboardWindow's GlassBackground); the page lets it show through
    /// unless the person asked macOS to reduce transparency or increase contrast, when it keeps its solid look.
    static var glassAllowed: Bool {
        let workspace = NSWorkspace.shared
        return !workspace.accessibilityDisplayShouldReduceTransparency && !workspace.accessibilityDisplayShouldIncreaseContrast
    }

    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        if Self.glassAllowed {
            let controller = configuration.userContentController
            controller.addUserScript(WKUserScript(source: Self.glassScript, injectionTime: .atDocumentStart, forMainFrameOnly: true))
            controller.add(WeakScriptHandler(context.coordinator), name: Coordinator.appearanceMessage)
        }
        let view = GlassWebView(frame: .zero, configuration: configuration)
        if Self.glassAllowed {
            // No page background of its own: the window's material is the backdrop (also under an overscroll).
            view.setValue(false, forKey: "drawsBackground")
            if #available(macOS 12.0, *) { view.underPageBackgroundColor = .clear }
        }
        view.onWindow = { [weak coordinator = context.coordinator] window in coordinator?.attach(window) }
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        context.coordinator.observe(view)
        view.load(URLRequest(url: pageURL))
        return view
    }

    static func dismantleNSView(_ view: WKWebView, coordinator: Coordinator) {
        view.configuration.userContentController.removeScriptMessageHandler(forName: Coordinator.appearanceMessage)
    }

    /// Marks the page as drawn over the window's glass (`native-glass` on <html>, which app.css styles) and tells
    /// the app the page's theme mode, so the material and title bar match it: `auto` follows macOS, `light` and
    /// `dark` are the dashboard's own choice. The mode is the `data-theme` attribute core.js sets (absent = auto).
    static let glassScript = """
    (function(){
      var root = document.documentElement;
      root.classList.add('native-glass');
      var last = null;
      function post(){
        var mode = root.getAttribute('data-theme') || 'auto';
        if (mode === last) return;
        last = mode;
        try { window.webkit.messageHandlers.\(Coordinator.appearanceMessage).postMessage(mode); } catch (e) {}
      }
      new MutationObserver(post).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
      document.addEventListener('DOMContentLoaded', post);
      post();
    })();
    """

    func updateNSView(_ view: WKWebView, context: Context) {
        // The page follows /api/sync itself. Changing cadence must not reload
        // it or reset its filters, scroll position, drawers and table state.
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        static let appearanceMessage = "atAppearance"

        private let host: String
        private let port: Int
        private let page: URL
        private let onNavigate: ((URL) -> Void)?
        /// When the page was last loaded again after WebKit ended its process.
        private var reloadedAt: Date?
        private var observation: NSKeyValueObservation?
        private weak var window: NSWindow?
        /// The page's last theme mode; kept until the web view is in a window.
        private var mode: String?

        init(origin: URL, page: URL, onNavigate: ((URL) -> Void)?) {
            host = origin.host ?? "127.0.0.1"
            port = origin.port ?? 80
            self.page = page
            self.onNavigate = onNavigate
        }

        func attach(_ window: NSWindow?) {
            self.window = window
            applyAppearance()
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            // Only the dashboard page itself, from its own origin, and only the three modes.
            guard message.name == Self.appearanceMessage, message.frameInfo.isMainFrame,
                  message.frameInfo.securityOrigin.host == host, message.frameInfo.securityOrigin.port == port,
                  let mode = message.body as? String, ["auto", "light", "dark"].contains(mode) else { return }
            self.mode = mode
            applyAppearance()
        }

        private func applyAppearance() {
            guard let window, let mode else { return }
            switch mode {
            case "light": window.appearance = NSAppearance(named: .aqua)
            case "dark": window.appearance = NSAppearance(named: .darkAqua)
            default: window.appearance = nil  // follow macOS, so the page's own `auto` follows it too
            }
        }

        func observe(_ view: WKWebView) {
            observation = view.observe(\.url, options: [.new]) { [weak self] view, _ in
                guard let current = view.url else { return }
                self?.onNavigate?(current)
            }
        }

        func webView(_ webView: WKWebView,
                     decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = navigationAction.request.url else {
                decisionHandler(.cancel)
                return
            }
            if url.scheme == "http", url.host == host, (url.port ?? 80) == port {
                decisionHandler(.allow)
                return
            }
            if navigationAction.navigationType == .linkActivated,
               let scheme = url.scheme, ["http", "https"].contains(scheme) {
                NSWorkspace.shared.open(url)
            }
            decisionHandler(.cancel)
        }

        /// WebKit ended the page's process: macOS reclaimed its memory, or the page crashed. The window would stay
        /// blank until the app was reopened, so load the page again where it was, as the Windows app does. A page
        /// that stops again soon after that reload gets a short note with a Reload link instead of a reload loop.
        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            var target = page
            if let current = webView.url, current.scheme == "http", current.host == host, (current.port ?? 80) == port {
                target = current
            }
            let now = Date()
            guard PageRecovery.shouldReload(lastReload: reloadedAt, now: now) else {
                webView.loadHTMLString(PageRecovery.stoppedPage(reload: target), baseURL: page)
                return
            }
            reloadedAt = now
            webView.load(URLRequest(url: target))
        }

        func webView(_ webView: WKWebView,
                     runJavaScriptAlertPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo,
                     completionHandler: @escaping () -> Void) {
            let alert = NSAlert()
            alert.messageText = "AgentTelemetry"
            alert.informativeText = message
            alert.addButton(withTitle: "OK")
            present(alert, in: webView.window) { _ in completionHandler() }
        }

        private func present(_ alert: NSAlert, in window: NSWindow?, completion: @escaping (NSApplication.ModalResponse) -> Void) {
            if let window {
                alert.beginSheetModal(for: window, completionHandler: completion)
            } else {
                completion(alert.runModal())
            }
        }
    }
}

/// When the dashboard page comes back by itself after WebKit ended its process. Like the Windows app's
/// `process_failure_action`, a page that stops again within 30 seconds of the last reload is not reloaded again.
enum PageRecovery {
    static let window: TimeInterval = 30

    static func shouldReload(lastReload: Date?, now: Date = Date()) -> Bool {
        guard let lastReload else { return true }
        return now.timeIntervalSince(lastReload) >= window
    }

    /// The note shown instead: the page's own address is the only link, so the navigation policy allows it.
    static func stoppedPage(reload: URL) -> String {
        let href = reload.absoluteString
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "\"", with: "&quot;")
            .replacingOccurrences(of: "<", with: "&lt;")
        return """
        <!doctype html><html><head><meta charset="utf-8"><meta name="color-scheme" content="light dark">
        <title>AgentTelemetry</title>
        <style>body{font:14px -apple-system,system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;
        text-align:center}main{max-width:26rem;padding:24px}h1{font-size:17px;margin:0 0 8px}p{margin:0 0 16px;opacity:.8}</style>
        </head><body><main><h1>The dashboard stopped</h1>
        <p>The page stopped again right after it was reloaded. Your data is safe.</p>
        <p><a href="\(href)">Reload the dashboard</a></p></main></body></html>
        """
    }
}

/// Tells the coordinator which window the page is in, so the page's theme can reach the window's appearance.
final class GlassWebView: WKWebView {
    var onWindow: ((NSWindow?) -> Void)?

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        onWindow?(window)
    }
}

/// WKUserContentController keeps its handlers alive; this keeps only a weak reference to the coordinator.
private final class WeakScriptHandler: NSObject, WKScriptMessageHandler {
    private weak var target: WKScriptMessageHandler?

    init(_ target: WKScriptMessageHandler) { self.target = target }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        target?.userContentController(controller, didReceive: message)
    }
}
