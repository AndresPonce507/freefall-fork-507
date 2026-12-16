import SwiftUI

/// The Drop: a circle (r 9, centre 16,16 in a 28 pt box) with a tangent point
/// at (3, 3), which is the hotspot.
public struct DropShape: Shape {
    public init() {}
    public func path(in rect: CGRect) -> Path {
        let k = rect.width / 28
        func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: rect.minX + x * k, y: rect.minY + y * k) }
        var path = Path()
        path.move(to: p(3, 3))
        path.addLine(to: p(18.43, 7.34))
        let c = p(16, 16)
        let a0 = atan2(7.34 - 16, 18.43 - 16)
        let a1 = atan2(18.43 - 16, 7.34 - 16)
        path.addArc(center: c, radius: 9 * k, startAngle: .radians(a0), endAngle: .radians(a1), clockwise: false)
        path.closeSubpath()
        return path
    }
}

/// Inner glyph: pause bars, check or "!".
struct BuddyGlyph: View {
    let state: BuddyState
    var body: some View {
        Group {
            switch state {
            case .paused, .waiting:
                HStack(spacing: 2.2) {
                    RoundedRectangle(cornerRadius: 0.8).frame(width: 2.2, height: 7)
                    RoundedRectangle(cornerRadius: 0.8).frame(width: 2.2, height: 7)
                }
            case .error:
                Text("!").font(.system(size: 10, weight: .heavy))
            case .done:
                Image(systemName: "checkmark").font(.system(size: 7.5, weight: .heavy))
            default:
                EmptyView()
            }
        }
        .foregroundStyle(.white)
        .position(x: 16, y: 16)
        .transition(.scale.combined(with: .opacity))
    }
}

/// The companion body with its state effects. 28 x 28, tip at (3, 3).
public struct BuddyView: View {
    public let state: BuddyState
    public var micLevel: Double = 0
    public var time: Double = 0
    public var burst: Double? = nil  // seconds since a done burst started
    /// The soft shadow round the body; off inside the top capsule.
    public var halo = true

    public init(state: BuddyState, micLevel: Double = 0, time: Double = 0, burst: Double? = nil, halo: Bool = true) {
        self.halo = halo
        self.state = state
        self.micLevel = micLevel
        self.time = time
        self.burst = burst
    }

    var glow: (Color, CGFloat, CGFloat) {
        switch state {
        case .waiting, .paused: return (Theme.Palette.hold.opacity(0.45), 7, 4)
        case .error: return (Theme.Palette.cutaway.opacity(0.4), 6, 4)
        case .working: return (Theme.Palette.canopy.opacity(0.55), 10, 6)
        default: return (Theme.Palette.canopy.opacity(0.40), 6, 4)
        }
    }

    public var body: some View {
        let reduce = Theme.Motion.reduce
        ZStack {
            if state == .listening {
                let lv = micLevel
                Circle().stroke(Theme.Palette.canopy, lineWidth: 1.6)
                    .frame(width: 22, height: 22)
                    .scaleEffect(reduce ? 1.3 : 1 + lv * 0.9)
                    .opacity(reduce ? 0.2 + lv * 0.5 : 0.55)
                    .position(x: 16, y: 16)
                if !reduce {
                    Circle().stroke(Theme.Palette.canopy, lineWidth: 1.2)
                        .frame(width: 22, height: 22)
                        .scaleEffect(1.3 + lv * 1.3)
                        .opacity(0.22)
                        .position(x: 16, y: 16)
                }
            }
            if let b = burst, b < 0.6 {
                Circle().stroke(Theme.Palette.landed, lineWidth: 2)
                    .frame(width: 22, height: 22)
                    .scaleEffect(0.6 + 1.6 * (b / 0.6))
                    .opacity(0.5 * (1 - b / 0.6))
                    .position(x: 16, y: 16)
            }
            // Two stacked fills so state colour crossfades instead of interpolating gradients.
            DropShape().fill(Theme.Gradient.body(for: .idle)).opacity(state.usesCanopy ? 1 : 0)
            DropShape().fill(Theme.Gradient.body(for: state)).opacity(state.usesCanopy ? 0 : 1)
            if state == .thinking {
                ShimmerBand(time: time).frame(width: 28, height: 28).clipped().mask(DropShape())
            }
            Ellipse().fill(.white.opacity(0.35)).frame(width: 9, height: 6)
                .rotationEffect(.degrees(-45)).position(x: 12.5, y: 12.5)
            if Theme.Accessibility.increaseContrast {
                DropShape().stroke(Theme.Palette.ink.opacity(0.6), lineWidth: 2.6)
            }
            DropShape().stroke(.white.opacity(0.95), lineWidth: 1.6)
            BuddyGlyph(state: state)
        }
        .frame(width: 28, height: 28)
        .compositingGroup()
        .shadow(color: halo ? glow.0 : .clear, radius: glow.1, y: glow.2)
        .animation(.easeInOut(duration: Theme.Duration.fast), value: state)
        .accessibilityHidden(true)
    }
}

extension BuddyState {
    var usesCanopy: Bool { !(self == .waiting || self == .paused || self == .error) }
}

/// A light band sweeping across at 115 degrees every 1.1 s.
struct ShimmerBand: View {
    let time: Double
    var body: some View {
        let phase: Double = time.truncatingRemainder(dividingBy: 1.1) / 1.1
        let colors: [Color] = [Color.clear, Color.white.opacity(0.8), Theme.Palette.sky.opacity(0.5), Color.clear]
        let x: CGFloat = -24 + 48 * CGFloat(phase)
        return LinearGradient(colors: colors, startPoint: .leading, endPoint: .trailing)
            .frame(width: 14, height: 48)
            .rotationEffect(.degrees(25))
            .offset(x: x)
            .frame(width: 28, height: 28)
    }
}

/// The square stop button.
struct StopButton: View {
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            ZStack {
                Circle().fill(Theme.Palette.ink.opacity(0.10))
                RoundedRectangle(cornerRadius: 1.5).fill(Theme.Palette.ink).frame(width: 7, height: 7)
            }
            .frame(width: 18, height: 18)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Stop task")
    }
}

/// The question in the top capsule: a quiet countdown ring, the question, No and Yes. The ring running out means no.
public struct ConfirmPill: View {
    public let summary: String
    public var detail = ""
    public let remaining: Double
    public let total: Double
    public var hovering = false
    public var onApprove: () -> Void
    public var onCancel: () -> Void

    public init(summary: String, detail: String = "", remaining: Double, total: Double, hovering: Bool = false,
                onApprove: @escaping () -> Void, onCancel: @escaping () -> Void)
    {
        self.summary = summary
        self.detail = detail
        self.remaining = remaining
        self.total = total
        self.hovering = hovering
        self.onApprove = onApprove
        self.onCancel = onCancel
    }

    /// Every word he reads or hears: a plain question with two answers, never a promise that it happens by itself.
    public static func words(summary: String) -> (shown: String, spoken: String, no: String, yes: String) {
        let q = summary.trimmingCharacters(in: CharacterSet(charactersIn: " .?!")) + "?"
        return (q, "Freefall asks: \(q) Click Yes to allow it.", "No", "Yes")
    }

    /// Escape says no; Yes has no key at all, so a stray Return can never approve.
    static let noKey: KeyboardShortcut = .cancelAction
    static let yesKey: KeyboardShortcut? = nil

    /// One line when it fits, else 720 pt wide and wrapped (a plain frame would give the text no width to wrap in).
    static func width(of text: String) -> CGFloat {
        min(720, ceil((text as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 12, weight: .semibold)]).width) + 6)
    }

    public var body: some View {
        let w = Self.words(summary: summary)
        HStack(spacing: 8) {
            ZStack {
                Circle().stroke(hovering ? Theme.Palette.hold.opacity(0.2) : Theme.Palette.ink.opacity(0.12), lineWidth: 2.2)
                Circle().trim(from: 0, to: total > 0 ? remaining / total : 0)
                    .stroke(Theme.Palette.hold, style: StrokeStyle(lineWidth: 2.2, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
            .frame(width: 22, height: 22)
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(w.shown).font(Theme.Typography.label).foregroundStyle(Theme.Palette.ink).lineLimit(4)
                if !detail.isEmpty {
                    Text(detail).font(Theme.Typography.label).foregroundStyle(Theme.Palette.ink.opacity(0.6)).lineLimit(2)
                }
            }
            .frame(width: max(Self.width(of: w.shown), detail.isEmpty ? 0 : Self.width(of: detail)), alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
            Rectangle().fill(Theme.Palette.hairlineStrong).frame(width: 0.5, height: 18)
            Button(w.no, action: onCancel)
                .buttonStyle(PillTextButton(color: Theme.Palette.ink, filled: true))
                .keyboardShortcut(Self.noKey)
            Button(w.yes, action: onApprove)
                .keyboardShortcut(Self.yesKey)
                .buttonStyle(PillTextButton(color: Theme.Palette.canopy, filled: false))
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(w.spoken)
        .accessibilityAction(named: w.no, onCancel)
        .accessibilityAction(named: w.yes, onApprove)
    }
}

/// A countdown for sending or deleting: what will happen and when, and a big Stop. There is no Yes; running out goes ahead.
public struct CountdownPill: View {
    public let summary: String
    public let remaining: Double
    public var onStop: () -> Void

    public init(summary: String, remaining: Double, onStop: @escaping () -> Void) {
        self.summary = summary
        self.remaining = remaining
        self.onStop = onStop
    }

    /// "Sending in 4" on screen and aloud (no stop word: the voice never promises a spoken stop); how to stop it is written on the pill.
    public static func words(summary: String, left: Int) -> (shown: String, spoken: String, label: String) {
        let s = summary.lowercased()
        let verb = s.contains("delete") || s.contains("trash") ? "Deleting" : s.contains("send") || s.contains("return") || s.contains("enter") ? "Sending" : "Going ahead"
        return ("\(verb) in \(left)", "\(verb) in \(left).", "\(verb) in \(left). Press Stop or Esc to cancel.")
    }

    public var body: some View {
        let w = Self.words(summary: summary, left: max(1, Int(remaining.rounded(.up))))
        HStack(spacing: 8) {
            Text(w.shown).font(Theme.Typography.label).foregroundStyle(Theme.Palette.ink)
            Text(summary).font(Theme.Typography.label).foregroundStyle(Theme.Palette.ink.opacity(0.6))
                .lineLimit(1).truncationMode(.middle).frame(maxWidth: 240, alignment: .leading)
            Rectangle().fill(Theme.Palette.hairlineStrong).frame(width: 0.5, height: 18)
            Button("Stop", action: onStop)
                .buttonStyle(PillTextButton(color: Theme.Palette.ink, filled: true, big: true))
                .keyboardShortcut(ConfirmPill.noKey)
            Text("or Esc").font(Theme.Typography.label).foregroundStyle(Theme.Palette.ink.opacity(0.6))
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(w.label)
        .accessibilityAction(named: "Stop", onStop)
    }
}

struct PillTextButton: ButtonStyle {
    let color: Color
    let filled: Bool
    var big = false
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Theme.Typography.label)
            .foregroundStyle(big ? Color(white: 0.08) : color)  // big: dark on a light fill, readable on any background
            .padding(.horizontal, big ? 18 : 9)
            .frame(height: big ? 44 : 22)  // a 44 pt target
            .background(Capsule().fill(big ? Color(white: configuration.isPressed ? 0.8 : 0.96) : filled ? Theme.Palette.ink.opacity(configuration.isPressed ? 0.14 : 0.07) : .clear)
                .padding(.vertical, big ? 6 : 0))
            .contentShape(Rectangle())
    }
}
