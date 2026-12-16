import AppKit
import SwiftUI

/// One screen as the icon needs it: Quartz frame, menu bar height and notch height (both 0 when hidden).
struct TopScreen: Equatable {
    var id: CGDirectDisplayID
    var frame: CGRect
    var menuBar: CGFloat
    var notch: CGFloat

    static var all: [TopScreen] { NSScreen.screens.map(TopScreen.init) }
}

extension TopScreen {
    init(_ s: NSScreen) {
        let id = (s.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value ?? CGMainDisplayID()
        self.init(id: id, frame: CGDisplayBounds(id), menuBar: s.frame.maxY - s.visibleFrame.maxY, notch: s.safeAreaInsets.top)
    }
}

/// The display the icon is on and its top edge in points from that display's top.
struct TopSpot: Equatable {
    var display: CGDirectDisplayID
    var y: CGFloat
    static let gap: CGFloat = 46  // clear of a browser's tabs and a window's title bar, so none of their buttons is under it
}

extension BuddyModel {
    enum TopContent: Equatable { case question, line(String), word(String) }

    /// On or busy, a sentence to show or a question to ask.
    var shows: Bool { state != .idle || bubble != nil || confirm != nil }
    /// The question's buttons and the stop button take clicks; a sentence never does.
    var hasButtons: Bool { confirm != nil || canStop }
    /// Stop shows only while there is something to stop.
    var canStop: Bool { [.listening, .thinking, .working, .waiting].contains(state) }
    /// A question wins over a sentence, a sentence over the state's word.
    var topContent: TopContent { confirm != nil ? .question : bubble.map { .line($0.text) } ?? .word(labelText) }

    /// Puts the icon on the screen with the pointer when it starts showing, below the menu bar and the notch,
    /// and takes it away when nothing shows. It stays put while a task works. While a question is up it follows
    /// him to another screen, and only then: a move within one screen changes nothing.
    func placeTop(pointer: CGPoint, screens: [TopScreen]) {
        guard shows else {
            if topSpot != nil { topSpot = nil }
            return
        }
        guard let s = screens.first(where: { $0.frame.contains(pointer) }) ?? screens.first else { return }
        guard topSpot == nil || (confirm != nil && topSpot?.display != s.id) else { return }
        if topSpot != nil, confirm?.auto == true { confirm?.seen = 0; confirm?.unseen = 0; confirm?.laidOut = false }  // a new four seconds there
        topSpot = TopSpot(display: s.id, y: max(s.menuBar, s.notch) + TopSpot.gap)
    }
}

extension BuddyModel {
    /// The screen is awake, nobody has locked it or switched users, and our window on it is showing. Unknown means no.
    static func screenAwakeAndUnlocked(_ display: CGDirectDisplayID) -> Bool {
        guard awakeAndUnlocked(display) else { return false }
        return (NSApp?.windows ?? []).contains {
            ($0 as? OverlayPanel).map { $0.displayID == display && $0.isVisible && $0.occlusionState.contains(.visible) } ?? false
        }
    }

    /// The screen is awake and nobody has locked it or switched users.
    static func awakeAndUnlocked(_ display: CGDirectDisplayID) -> Bool {
        guard CGDisplayIsAsleep(display) == 0, let session = CGSessionCopyCurrentDictionary() as? [String: Any] else { return false }
        return session["CGSSessionScreenIsLocked"] as? Bool != true && session["kCGSSessionOnConsoleKey"] as? Bool == true
    }

    var sightDisplay: CGDirectDisplayID { topSpot?.display ?? CGMainDisplayID() }

    /// Our window is on the screen the pill is placed on.
    var panelShows: Bool { topSpot.map { screenReady($0.display) } ?? false }

    /// He can see this question: its window shows, and a countdown's pill was drawn after the countdown began.
    func isSeen(_ c: Confirm) -> Bool { panelShows && (!c.auto || (c.laidOut && pillRect != nil)) }

    /// A question or countdown whose window cannot show although the screen is awake and unlocked: at 0.2 s unhide the app
    /// and order the panel front, at 1 s build the panels once more. It never touches the seconds he has seen.
    func repairSight(dt: Double) {
        guard confirm != nil, !panelShows, screenAwake(sightDisplay) else { dark = 0; repairs = 0; return }
        dark += dt
        if repairs < 1, dark >= 0.2 { repairs = 1; reshow(1) }
        if repairs < 2, dark >= 1 {
            repairs = 2
            pillRect = nil  // the new panel reports where it drew, not the old frame
            confirm?.laidOut = false
            reshow(2)
        }
    }
}

/// The capsule at the top centre of the screen: the Freefall icon, then the state's word, a sentence or the question.
struct TopIcon: View {
    @ObservedObject var model: BuddyModel
    let time: Double

    /// In 0.25 s from the top edge, out in 0.2 s; Reduce Motion only fades.
    static var transition: AnyTransition {
        let t: AnyTransition = Theme.Motion.reduce ? .opacity : .opacity.combined(with: .offset(y: -10))
        return .asymmetric(insertion: t.animation(.easeOut(duration: 0.25)), removal: t.animation(.easeIn(duration: 0.2)))
    }

    private var frameReader: some View {
        GeometryReader { g in Color.clear.preference(key: PillFrameKey.self, value: g.frame(in: .named("overlay"))) }
    }

    /// The last word or sentence shown, kept while the capsule fades out so it never shows empty.
    @State private var kept = ""

    var body: some View {
        let content = model.shows ? model.topContent : .word(kept)
        HStack(spacing: 8) {
            BuddyView(state: model.state, micLevel: model.micLevel, time: time, burst: model.burstStart.map { time - $0 }, halo: false)
                .scaleEffect(0.78).frame(width: 22, height: 22)
            switch content {
            case .question:
                if let c = model.confirm, c.auto {
                    CountdownPill(summary: c.summary, remaining: c.remaining(at: time), onStop: { model.tapConfirm(false) })
                        .background(frameReader)
                } else if let c = model.confirm {
                    ConfirmPill(summary: c.summary, detail: c.detail, remaining: c.remaining(at: time), total: c.total, hovering: c.hoverStart != nil,
                                onApprove: { model.tapConfirm(true) }, onCancel: { model.tapConfirm(false) })
                        .onHover { model.hoverConfirm($0) }
                        .background(frameReader)
                }
            case .line(let text):
                words(text).opacity(model.bubble?.opacity(at: time) ?? 1)
            case .word(let text):
                words(text)
            }
            if content != .question && model.canStop {
                StopButton { model.onStop?() }.background(frameReader)
            }
        }
        .padding(.leading, 10)
        .padding(.trailing, 8)
        .padding(.vertical, model.confirm?.auto == true && content == .question ? 0 : 6)  // the countdown's Stop is 44 pt tall itself
        .frame(minHeight: 34)
        .fixedSize()
        .floatingSurface(RoundedRectangle(cornerRadius: 17, style: .continuous), material: .ultraThinMaterial)
        .environment(\.colorScheme, .dark)
        .animation(Theme.Motion.reduce ? nil : Theme.Motion.snappy, value: content)
        .onChange(of: content) { _, c in
            switch c {
            case .line(let t), .word(let t): if !t.isEmpty { kept = t }
            case .question: kept = BuddyState.waiting.word
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Freefall")
    }

    /// One line, cut in the middle when it is too long.
    private func words(_ text: String) -> some View {
        Text(text).font(Theme.Typography.label).foregroundStyle(Theme.Palette.ink)
            .lineLimit(1).truncationMode(.middle).frame(maxWidth: 480)
    }
}
