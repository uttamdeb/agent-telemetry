import Foundation
import SwiftUI

// The dashboard window until the local service answers. Pulsar, the part that reads the coding tools' logs, is shown
// at work. Opening AgentTelemetry already means tracking, so the starting page has nothing to press: the dashboard
// replaces it by itself. A button appears only when someone has to act: after a pause they chose, or a failure.
//
// The progress is real. While it starts, the service prints "[scan] 120/3310 files..." as it reads the logs
// (dashboard.py, refresh(verbose=True)); StartupOutputReader turns those lines into StartupProgress. A service that
// was already running prints nothing here, so its bar has no numbers. Motion stops when Reduce Motion is on.

/// How far the local service's start has got, from the lines it prints while starting.
struct StartupProgress: Equatable {
    enum Stage: Int, Comparable {
        /// Launching, and loading the usage history saved last time.
        case waking
        /// Reading the logs: `done` of `total` files.
        case reading
        /// Every log read; the dashboard opens in a moment.
        case finishing

        static func < (lhs: Stage, rhs: Stage) -> Bool { lhs.rawValue < rhs.rawValue }
    }

    var stage: Stage = .waking
    var done = 0
    var total = 0

    /// Share of the logs read, when the service has said how many there are.
    var fraction: Double? {
        switch stage {
        case .waking: return nil
        case .reading: return total > 0 ? min(1, Double(done) / Double(total)) : nil
        case .finishing: return 1
        }
    }

    /// One line of the service's output. A start only moves forward.
    mutating func read(line: Substring) {
        if line.contains("[init] parsing local logs") {
            if stage < .reading { stage = .reading }
        } else if let marker = line.range(of: "[scan] ") {
            guard stage <= .reading, let (count, of) = Self.counts(line[marker.upperBound...]) else { return }
            stage = .reading
            if total != of {
                total = of
                done = count
            } else {
                done = max(done, count)
            }
        } else if line.contains("[init] "), line.contains(" files in ") {
            stage = .finishing
            done = max(done, total)
        }
    }

    /// "120/3310 files..." → (120, 3310). Anything else, or a count past its total, is not progress.
    private static func counts(_ text: Substring) -> (Int, Int)? {
        let digits = text.prefix { $0.isASCII && $0.isNumber }
        let rest = text.dropFirst(digits.count)
        guard rest.first == "/" else { return nil }
        let totalDigits = rest.dropFirst().prefix { $0.isASCII && $0.isNumber }
        guard rest.dropFirst(1 + totalDigits.count).hasPrefix(" files"),
              digits.count <= 8, totalDigits.count <= 8,
              let count = Int(digits), let total = Int(totalDigits), total > 0, count <= total else { return nil }
        return (count, total)
    }
}

/// Splits one output pipe into lines ("\n", or "\r" for the scan counter, which rewrites its line) and keeps the
/// progress they report. The pipe's handler calls it one chunk at a time, never concurrently.
final class StartupOutputReader: @unchecked Sendable {
    private var carry = ""
    private(set) var progress = StartupProgress()

    /// The progress after this chunk, when the chunk changed it.
    func read(_ data: Data) -> StartupProgress? {
        let text = carry + String(decoding: data, as: UTF8.self)
        var lines = text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
        // The last piece has no line end yet; keep a bounded tail of it for the next chunk.
        carry = String((lines.popLast() ?? "").suffix(240))
        let before = progress
        for line in lines { progress.read(line: line) }
        return progress == before ? nil : progress
    }
}


/// The dashboard's own colours (static/app.css), so this page reads as the same app as the page that replaces it:
/// ink and paper, the brand mark's green live dot, and colour only where it means something.
struct StartingTheme {
    let dark: Bool
    var text: Color { dark ? Color(hex: 0xECEEF2) : Color(hex: 0x101318) }
    var paper: Color { dark ? Color(hex: 0x0B0C0F) : Color(hex: 0xF6F7F9) }
    var text2: Color { dark ? Color(hex: 0xA7AEB8) : Color(hex: 0x4F5763) }
    var text3: Color { dark ? Color(hex: 0x7E8691) : Color(hex: 0x6E7682) }
    var good: Color { dark ? Color(hex: 0x3FB96F) : Color(hex: 0x16803C) }
    var warn: Color { dark ? Color(hex: 0xE0A83A) : Color(hex: 0xA86A00) }
    var bar: Color { dark ? Color(hex: 0xB8BFC9) : Color(hex: 0x4A525E) }
    var track: Color { dark ? Color.white.opacity(0.08) : Color(hex: 0x101318).opacity(0.07) }
    /// The release notes' ✦ green.
    var sparkle: Color { dark ? Color(hex: 0x69D193) : Color(hex: 0x27864F) }
    /// The live dot's pulse (.livedot in app.css).
    var pulse: Color { Color(hex: 0x3FB96F) }
}

private extension Color {
    init(hex: UInt32) {
        self.init(.sRGB, red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255, opacity: 1)
    }
}

struct StartingView: View {
    let status: BackendStatus
    let progress: StartupProgress
    /// When this start began: the clock the motion and the rotating lines run on.
    let began: Date
    /// Starts the service again: the button after a pause or a failure.
    let retry: () -> Void
    /// A fixed moment for still pictures (previews and tests); nil runs the animation.
    var still: TimeInterval?

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: still != nil || reduceMotion)) { context in
            page(at: still ?? (reduceMotion ? 1.6 : context.date.timeIntervalSince(began)))
        }
    }

    enum Mood { case working, saving, resting, troubled }

    private var mood: Mood {
        switch status {
        case .starting, .running, .connectedToExisting: return .working
        case .stopping: return .saving
        case .stopped: return .resting
        case .needsAttention: return .troubled
        }
    }

    private func page(at time: TimeInterval) -> some View {
        let theme = StartingTheme(dark: colorScheme == .dark)
        return VStack(spacing: 0) {
            LiveMark(time: time, mood: mood, theme: theme, still: reduceMotion && still == nil)
                .frame(width: 300, height: 230)
                .accessibilityHidden(true)
            Text(title)
                .font(.system(size: 23, weight: .semibold))
                .tracking(-0.45)
                .foregroundStyle(theme.text)
                .multilineTextAlignment(.center)
                .accessibilityAddTraits(.isHeader)
            line(at: time, theme: theme)
                .padding(.top, 8)
            if mood == .working || mood == .saving {
                LiveBar(fraction: mood == .saving ? nil : progress.fraction, time: time, theme: theme)
                    .frame(width: 320, height: 12)
                    .padding(.top, 28)
                    .accessibilityElement()
                    .accessibilityLabel(title)
                    .accessibilityValue(caption ?? "")
                if let caption {
                    Text(caption)
                        .font(.system(size: 12, weight: .medium).monospacedDigit())
                        .foregroundStyle(theme.text2)
                        .padding(.top, 10)
                        .accessibilityHidden(true)
                }
            }
            if mood == .working {
                HStack(spacing: 8) {
                    LiveDot(time: time, color: theme.good, pulse: theme.pulse)
                    Text("The dashboard opens here by itself.")
                }
                .font(.system(size: 12))
                .foregroundStyle(theme.text3)
                .padding(.top, 30)
            } else if mood == .resting || mood == .troubled {
                Button(mood == .resting ? "Resume" : "Try again", action: retry)
                    .buttonStyle(PrimaryButton(theme: theme))
                    .padding(.top, 22)
            }
        }
        .padding(32)
        .frame(maxWidth: 560)
    }

    private var title: String {
        switch mood {
        case .saving: return "Saving your history"
        case .resting: return "Paused"
        case .troubled: return "Pulsar hit a snag"
        case .working:
            switch progress.stage {
            case .waking: return "Waking up Pulsar"
            case .reading: return "Reading your logs"
            case .finishing: return "Almost there"
            }
        }
    }

    /// Under the bar: how far the reading is, when the service says.
    private var caption: String? {
        guard mood == .working else { return nil }
        switch progress.stage {
        case .waking: return "Opening your usage history…"
        case .finishing: return "Opening the dashboard…"
        case .reading:
            guard let fraction = progress.fraction else { return "Finding your logs…" }
            let percent = Int((fraction * 100).rounded(.down))
            return "\(progress.done.formatted()) of \(progress.total.formatted()) logs · \(percent)%"
        }
    }

    /// Lines Pulsar says while it works, one at a time. Each is true of what it does.
    static let workingLines = [
        "Pulsar reads the logs your coding tools keep, right here on this Mac.",
        "Counting tokens, so you don’t have to.",
        "Pricing them at list rates. An estimate, not a bill.",
        "Sorting it all by tool, model, project and hour.",
        "The first start reads everything. After that, only what’s new.",
    ]

    @ViewBuilder
    private func line(at time: TimeInterval, theme: StartingTheme) -> some View {
        switch mood {
        case .working:
            let period = 5.0
            let index = reduceMotion ? 0 : Int(max(0, time) / period) % Self.workingLines.count
            let phase = max(0, time).truncatingRemainder(dividingBy: period)
            let fade = reduceMotion ? 1 : min(1, phase / 0.45, (period - phase) / 0.45)
            Text(Self.workingLines[index])
                .font(.system(size: 14))
                .foregroundStyle(theme.text2)
                .multilineTextAlignment(.center)
                .opacity(fade)
                .offset(y: reduceMotion ? 0 : (1 - fade) * 4)
                .frame(minHeight: 20)
        case .saving:
            Text("Putting every count away safely before stopping.")
                .font(.system(size: 14))
                .foregroundStyle(theme.text2)
        case .resting:
            Text("Nothing new is being counted right now.")
                .font(.system(size: 14))
                .foregroundStyle(theme.text2)
        case .troubled:
            Text(status.message ?? "Something stopped the local service.")
                .font(.system(size: 14))
                .foregroundStyle(theme.text2)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The dashboard's primary button (.btn.primary): ink on paper, turned around.
private struct PrimaryButton: ButtonStyle {
    let theme: StartingTheme

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(theme.paper)
            .padding(.horizontal, 16)
            .frame(height: 34)
            .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(theme.text))
            .opacity(configuration.isPressed ? 0.8 : 1)
    }
}

/// 0…1…0 over `period` seconds.
private func wave(_ time: TimeInterval, period: Double, offset: Double = 0) -> Double {
    0.5 - 0.5 * cos((time / period + offset) * 2 * .pi)
}

private func fract(_ value: Double) -> Double { value - floor(value) }

private func ease(_ value: Double) -> Double {
    let t = min(1, max(0, value))
    return t * t * (3 - 2 * t)
}

/// The dashboard's live dot: green, with a ring that swells and fades every 2.6 s.
private struct LiveDot: View {
    let time: TimeInterval
    let color: Color
    let pulse: Color
    var size: CGFloat = 8

    var body: some View {
        let p = fract(time / 2.6)
        let spread = p < 0.7 ? p / 0.7 : 1
        ZStack {
            Circle()
                .fill(pulse.opacity(0.45 * (1 - spread)))
                .frame(width: size + 14 * spread, height: size + 14 * spread)
            Circle().fill(color).frame(width: size, height: size)
        }
        .frame(width: size + 14, height: size + 14)
    }
}

/// The brand mark (index.html .mark) brought to life: its pulse line draws itself, the green dot beats as the line
/// reaches it and sends pulses out, sparkles twinkle, and bits of log drift in to be read.
private struct LiveMark: View {
    let time: TimeInterval
    let mood: StartingView.Mood
    let theme: StartingTheme
    /// Reduce Motion: the finished mark, no drifting.
    let still: Bool

    private static let sparkles: [(x: Double, y: Double, size: Double, seed: Double, green: Bool)] = [
        (0.16, 0.18, 3.2, 0.10, true), (0.84, 0.13, 2.4, 0.55, false), (0.91, 0.58, 3.4, 0.30, true),
        (0.09, 0.70, 2.6, 0.80, false), (0.31, 0.05, 1.8, 0.65, false), (0.69, 0.94, 2.2, 0.15, true),
        (0.24, 0.90, 1.8, 0.45, false), (0.97, 0.34, 1.8, 0.90, false), (0.03, 0.42, 2.0, 0.25, true),
        (0.80, 0.80, 1.6, 0.70, false),
    ]
    private static let bits = ["{ }", "</>", "#", "$", "=>", "( )", "//"]
    /// The live dot's rhythm (.livedot, 2.6 s), and when in each beat the signal reaches the dot.
    private static let beat = 2.6
    private static let arrival = 1.15

    var body: some View {
        Canvas { context, size in
            let tile = min(size.width, size.height) * 0.5
            let origin = CGPoint(x: (size.width - tile) / 2, y: (size.height - tile) / 2)
            let scale = tile / 32
            func point(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: origin.x + x * scale, y: origin.y + y * scale) }
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            let dot = point(25.2, 15)
            let working = mood == .working && !still
            // Green belongs to a service that is running or saving; a paused or stuck one is ink only.
            let cheerful = mood == .working || mood == .saving

            // Sparkles, in ink and the release notes' green.
            for spark in Self.sparkles {
                let shine = still ? 0.7 : 0.2 + 0.8 * wave(time, period: 2.3 + spark.seed * 1.7, offset: spark.seed)
                let alpha = (mood == .resting ? 0.5 : 1) * shine
                sparkle(&context, at: CGPoint(x: spark.x * size.width, y: spark.y * size.height),
                        size: spark.size * (0.85 + 0.3 * shine),
                        color: (spark.green && cheerful ? theme.sparkle : theme.text3).opacity(alpha))
            }

            // Bits of log drift in toward the mark and are taken in.
            if working {
                for (index, bit) in Self.bits.enumerated() {
                    let seed = Double(index) / Double(Self.bits.count)
                    let p = fract(time / 3.4 + seed * 1.31)
                    let angle = seed * 2 * .pi + 0.35
                    let radius = tile * (1.05 - 0.42 * ease(p))
                    let at = CGPoint(x: center.x + cos(angle) * radius * 1.25, y: center.y + sin(angle) * radius * 0.92)
                    var text = context.resolve(Text(bit).font(.system(size: 10, weight: .medium, design: .monospaced)))
                    text.shading = .color(theme.text3.opacity(sin(p * .pi) * 0.75))
                    context.draw(text, at: at)
                }
            }

            // The mark: an ink tile (the page's text colour) with the line in paper and the green dot.
            let tileRect = CGRect(origin: origin, size: CGSize(width: tile, height: tile))
            context.fill(Path(roundedRect: tileRect, cornerRadius: 8 * scale, style: .continuous), with: .color(theme.text))

            var pulseLine = Path()
            pulseLine.move(to: point(5.5, 18))
            pulseLine.addLine(to: point(9.7, 18))
            pulseLine.addLine(to: point(12.5, 10.5))
            pulseLine.addLine(to: point(17.1, 23.5))
            pulseLine.addLine(to: point(20.3, 15))
            pulseLine.addLine(to: point(22.5, 15))
            let stroke = StrokeStyle(lineWidth: 2.6 * scale, lineCap: .round, lineJoin: .round)
            // Working: a signal runs along the line every beat (2.6 s, the live dot's rhythm) and the dot beats
            // as it arrives. The mark itself always stays whole.
            var beat = 0.0
            if working {
                let t = fract(time / Self.beat) * Self.beat
                let head = ease(t / Self.arrival)
                beat = t >= Self.arrival && t < Self.arrival + 0.45 ? sin((t - Self.arrival) / 0.45 * .pi) : 0
                // The whole line flares as the signal lands, then settles back to half bright.
                let flare = t >= Self.arrival ? 1 - (t - Self.arrival) / (Self.beat - Self.arrival) : 0
                context.stroke(pulseLine, with: .color(theme.paper.opacity(0.55 + 0.45 * flare)), style: stroke)
                if t < Self.arrival + 0.25 {
                    context.stroke(pulseLine.trimmedPath(from: max(0, head - 0.38), to: head),
                                   with: .color(theme.paper), style: stroke)
                }
            } else {
                context.stroke(pulseLine, with: .color(theme.paper), style: stroke)
            }
            // Pulses go out from the dot, like the live dot's ring but out into the page.
            let ringColor = mood == .troubled ? theme.warn : theme.pulse
            if mood == .working || mood == .saving {
                let period = mood == .working ? Self.beat : 3.6
                // Each ring leaves the dot as the signal arrives.
                let lag = mood == .working ? Self.arrival : 0
                for ring in 0..<2 {
                    let p = still ? 0.35 : fract((time - lag) / period + Double(ring) / 2)
                    let radius = 3 * scale + p * tile * 0.95
                    context.stroke(Path(ellipseIn: CGRect(x: dot.x - radius, y: dot.y - radius,
                                                          width: radius * 2, height: radius * 2)),
                                   with: .color(ringColor.opacity(0.45 * (1 - p))), lineWidth: 1.5)
                }
            }

            let dotColor = mood == .resting ? theme.text3 : (mood == .troubled ? theme.warn : theme.good)
            let dotRadius = 2.9 * scale * (1 + 0.22 * beat)
            context.fill(Path(ellipseIn: CGRect(x: dot.x - dotRadius, y: dot.y - dotRadius,
                                                width: dotRadius * 2, height: dotRadius * 2)), with: .color(dotColor))

            // Paused: z's float up from the dot.
            if mood == .resting {
                for index in 0..<3 {
                    let p = still ? Double(index) / 3 + 0.15 : fract(time / 3.2 + Double(index) / 3)
                    var text = context.resolve(Text("z").font(.system(size: 12 + CGFloat(index) * 3, weight: .semibold,
                                                                     design: .rounded)))
                    text.shading = .color(theme.text3.opacity(sin(p * .pi) * 0.9))
                    context.draw(text, at: CGPoint(x: dot.x + tile * (0.16 + 0.28 * p), y: dot.y - tile * (0.12 + 0.5 * p)))
                }
            }
        }
    }

    /// A four-pointed ✦.
    private func sparkle(_ context: inout GraphicsContext, at point: CGPoint, size: Double, color: Color) {
        var path = Path()
        let long = size * 2.2
        let thin = size * 0.42
        path.move(to: CGPoint(x: point.x, y: point.y - long))
        path.addQuadCurve(to: CGPoint(x: point.x + long, y: point.y), control: CGPoint(x: point.x + thin, y: point.y - thin))
        path.addQuadCurve(to: CGPoint(x: point.x, y: point.y + long), control: CGPoint(x: point.x + thin, y: point.y + thin))
        path.addQuadCurve(to: CGPoint(x: point.x - long, y: point.y), control: CGPoint(x: point.x - thin, y: point.y + thin))
        path.addQuadCurve(to: CGPoint(x: point.x, y: point.y - long), control: CGPoint(x: point.x - thin, y: point.y - thin))
        context.fill(path, with: .color(color))
    }
}

/// The progress bar, drawn like the mark: a line in the dashboard's bar colour that ends in the green live dot.
/// Without numbers, a short line sweeps across instead.
private struct LiveBar: View {
    let fraction: Double?
    let time: TimeInterval
    let theme: StartingTheme

    var body: some View {
        GeometryReader { geometry in
            let width = geometry.size.width
            let height: CGFloat = 6
            let dot: CGFloat = 12
            ZStack(alignment: .leading) {
                Capsule().fill(theme.track).frame(height: height)
                if let fraction {
                    let filled = max(dot, width * fraction)
                    Capsule().fill(theme.bar).frame(width: filled, height: height)
                    LiveDot(time: time, color: theme.good, pulse: theme.pulse, size: dot)
                        .offset(x: filled - dot / 2 - 7 - dot / 2)
                } else {
                    let length = width * 0.3
                    let p = ease(fract(time / 2.0) * 1.15)
                    let x = -length + (width + length) * p
                    ZStack(alignment: .leading) {
                        Capsule().fill(theme.bar).frame(width: length).offset(x: x)
                    }
                    .frame(width: width, height: height, alignment: .leading)
                    .clipShape(Capsule())
                    LiveDot(time: time, color: theme.good, pulse: theme.pulse, size: dot)
                        .offset(x: x + length - dot / 2 - 7 - dot / 2)
                        .opacity(x + length > 0 && x + length < width + dot ? 1 : 0)
                }
            }
            .frame(width: width, height: geometry.size.height)
        }
        .animation(.easeOut(duration: 0.45), value: fraction)
    }
}
