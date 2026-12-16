import AppKit
import Combine
import QuartzCore
import SwiftUI

/// State of the companion and everything around it (the top-centre icon with its
/// word, sentence and question, ink). Positions are Quartz global points. Advanced by
/// `OverlayController` while `animating`, and once at each `nextDeadline`; views read `pose` and the published fields.
public final class BuddyModel: ObservableObject {
    public struct Pose: Equatable {
        public var tip: CGPoint = .zero
        public var tilt: Double = 0
        public var scale: Double = 1
        public var trail: [TrailDot] = []
        public var shake: CGFloat = 0
        public var time: Double = 0
    }

    public struct TrailDot: Equatable, Identifiable {
        public var id: Int
        public var point: CGPoint
        public var size: CGFloat
        public var alpha: Double
    }

    public struct Confirm: Equatable {
        public var id: String
        public var summary: String
        /// Who it goes to and what he wrote: drawn on the card, never spoken or announced.
        public var detail = ""
        public var total: Double
        public var start: Double
        public var pausedFor: Double = 0
        public var hoverStart: Double?
        /// A countdown: running out means yes, but only once `seen` reaches `total`.
        public var auto = false
        /// Seconds the countdown has run on a pill he could see; only this runs it out, never the clock.
        public var seen: Double = 0
        var unseen: Double = 0
        var waited: Double = 0
        var laidOut = false
        var cuedAgain = false
        public func remaining(at time: Double) -> Double {
            if auto { return max(0, total - seen) }
            let paused = pausedFor + (hoverStart.map { time - $0 } ?? 0)
            return max(0, total - (time - start - paused))
        }
    }

    /// A drawing on the overlay. Shapes: circle, rect (inspect), highlight,
    /// arrow (from `rect.origin` to `end`), label (a bubble next to `rect`),
    /// text. Fades out over its last `fade` seconds.
    public struct Ink: Identifiable, Equatable {
        public var id = UUID()
        public var shape: String
        public var rect: CGRect  // global points
        public var color: Color
        public var until: Double
        public var text: String?
        /// Arrow head, global points.
        public var end: CGPoint?
        /// Draw only inside these rects (the target app's windows, global
        /// points); nil draws anywhere.
        public var clip: [CGRect]?
        public var fade: Double = 0.8

        public func opacity(at t: Double) -> Double {
            guard fade > 0 else { return t < until ? 1 : 0 }
            return max(0, min(1, (until - t) / fade))
        }
    }

    /// The most a Guide mark stays up (seconds): it goes sooner when he clicks it or the next lesson clears it.
    public static let guideInkSeconds = 60.0
    /// How long the companion waits at a Guide point (seconds).
    public static let guideHoldSeconds = 6.0

    @Published public var state: BuddyState = .idle
    @Published public var labelText: String = ""
    @Published public private(set) var pose = Pose()
    @Published public var bubble: Bubble?
    /// Where the top-centre icon sits while it shows; nil when nothing shows.
    @Published var topSpot: TopSpot?
    @Published public var confirm: Confirm?
    /// Questions that came while one was on the screen; each waits its turn and counts down only once shown.
    var queued: [(id: String, summary: String, countdown: Double, auto: Bool, detail: String)] = []
    /// When the microphone last heard anything; a quiet listener lets the overlay's timer sleep.
    var lastSound: Double = 0
    @Published public var micLevel: Double = 0
    @Published public var ink: [Ink] = []
    @Published public private(set) var burstStart: Double?
    @Published public private(set) var ripple: (point: CGPoint, time: Double)? {
        didSet {}
    }

    public var followPointer = true
    /// False in the app: the Mac's own pointer is the icon, so nothing flies; clicks run at once.
    public var companion = true
    /// Global frame of the visible pill (for click routing), set by the view.
    public var pillRect: CGRect? {
        didSet {
            onWake?()
            if pillRect != nil, confirm?.auto == true { confirm?.laidOut = true }  // drawn after the countdown began
        }
    }
    /// Each screen reports its own pill; an old screen's empty report landing after the new screen's must not erase the rect.
    func pillReported(_ rect: CGRect?, on display: CGDirectDisplayID) {
        if rect == nil, let spot = topSpot, spot.display != display { return }
        pillRect = rect
    }
    public var onStop: (() -> Void)?
    public var onConfirm: ((String, Bool) -> Void)?
    /// Said aloud once, when a countdown begins to show.
    public var onCountdown: ((String) -> Void)?
    /// The two-note cue for a question that needs him; the app sets it, so tests stay silent.
    public var chime: () -> Void = {}
    static let cueAgainAfter = 20.0
    /// Is the screen the pill is on awake and unlocked, with the pill's window showing? Set by the app; no until then.
    var screenReady: (CGDirectDisplayID) -> Bool = BuddyModel.screenAwakeAndUnlocked
    /// Is that screen awake and unlocked, whatever our window does? A pill that cannot show there is ours to repair.
    var screenAwake: (CGDirectDisplayID) -> Bool = BuddyModel.awakeAndUnlocked
    /// Repairs a pill that cannot show on a screen that is awake: 1 unhides the app and orders the panel front, 2 builds the panels again.
    public var reshow: (Int) -> Void = { _ in }
    var dark = 0.0
    var repairs = 0
    /// Why the answer being sent is a no, for the engine's list; set only while `onConfirm` runs.
    public private(set) var answerReason: String?
    static let notShownReason = "not_shown"
    /// Is the session open and not stopped? Set by the session; no until then.
    var sessionLive: () -> Bool = { false }
    /// Freefall is speaking: the microphone drops his words meanwhile, so a countdown does not count. Set by the session.
    var deaf: () -> Bool = { false }
    static let notShown = "I didn't do it, because I couldn't show you the countdown."
    /// Asks the overlay to step the model again (it stops its timer when nothing moves).
    var onWake: (() -> Void)?

    /// A flight or a waiting click never moves published state by itself, so each wakes the overlay.
    var flight: Flight? { didSet { if flight != nil { onWake?() } } }
    var landing: [(Double, () -> Void)] = [] { didSet { if !landing.isEmpty { onWake?() } } }
    var velocity = CGPoint.zero
    var springing = false
    var lastAdvance: Double = 0
    var errorStart: Double?
    var stateReset: Double?
    /// A label that came while an error is up; shown when the error's 4 s end.
    var heldLabel: (state: BuddyState, text: String?)?
    var rawLevel: Double = 0

    public init() {
        let p = Displays.pointer
        pose.tip = CGPoint(x: p.x + Theme.Buddy.restOffset.width, y: p.y + Theme.Buddy.restOffset.height)
    }

    public static var now: Double { CACurrentMediaTime() }

    /// True while something on screen changes from frame to frame; the overlay steps at 60 Hz only then.
    func animating(at t: Double) -> Bool {
        let shaking = !Theme.Motion.reduce && errorStart.map { t - $0 < 0.4 } == true
        let fading = (bubble.map { t >= $0.fadeStart } ?? false) || ink.contains { t >= $0.until - $0.fade }
        return springing || flight != nil || burstStart != nil || ripple != nil || confirm != nil
            || shaking || pose.shake != 0 || fading || abs(micLevel - rawLevel) > 0.002
            || (state == .thinking && !Theme.Motion.reduce) || (state == .listening && t - lastSound < 2)
    }

    /// The next moment a step is owed while nothing animates before it: a hold or reset ending, a landing, a fade starting.
    var nextDeadline: Double? {
        ([holdUntil, stateReset, bubble?.fadeStart].compactMap { $0 } + landing.map(\.0) + ink.map { $0.until - $0.fade }).min()
    }

    // MARK: - Commands from the session

    public func setLabel(_ label: String, detail: String? = nil) {
        let s = BuddyState(label: label)
        set(state: s, text: s == .working ? String((detail ?? label).prefix(28)) : (s == .idle ? "" : label))
    }

    public func set(state s: BuddyState, text: String? = nil) {
        if confirm != nil, s != .waiting { return }  // a question is ended by him, its countdown or the engine, never by a state
        // An error stays up for its 4 s; what comes meanwhile waits, but a held error is not replaced by a plain label.
        if state == .error, stateReset != nil, s != .waiting {  // a question is never held behind an error
            if heldLabel?.state != .error || s == .error { heldLabel = (s, text) }
            return
        }
        heldLabel = nil
        if s != .listening, s != .thinking, bubble?.style == .transcript { bubble = nil }  // his words give way to what it does
        let changed = s != state
        state = s
        labelText = text ?? s.word
        if changed && s == .listening { lastSound = Self.now }
        if changed {
            Announcer.shared.announce("Freefall is \(labelText.isEmpty ? "idle" : labelText)")
        }
        errorStart = s == .error ? Self.now : nil
        if s == .done { burstStart = Self.now }
        let fullStop = s == .paused && !Yielding.isPause(labelText)  // "Paused" ends a stop; a task paused for him keeps its words
        stateReset = (s == .error || s == .done || fullStop) ? Self.now + 4 : nil
    }

    public func showError(_ text: String) { set(state: .error, text: String(text.prefix(40))) }

    public func say(_ text: String) { bubble = Bubble(text: text, style: .say, start: Self.now) }
    public func transcript(_ text: String) { bubble = Bubble(text: text, style: .transcript, start: Self.now) }

    /// Seconds a countdown shows, at least, whatever the engine asks.
    public static let countdownSeconds = 4.0

    public func requestConfirm(id: String, summary: String, countdown: Double, auto: Bool = false, detail: String = "") {
        let auto = auto && countdown > 0  // no time given is not a countdown
        if confirm == nil { show(id: id, summary: summary, countdown: countdown, auto: auto, detail: detail) } else { queued.append((id, summary, countdown, auto, detail)) }
    }

    private func show(id: String, summary: String, countdown: Double, auto: Bool, detail: String) {
        let total = auto ? max(countdown, Self.countdownSeconds) : max(1, countdown)
        let c = Confirm(id: id, summary: String(summary.prefix(300)), detail: String(detail.prefix(300)), total: total, start: Self.now, auto: auto)
        confirm = c
        set(state: .waiting, text: "Waiting for you")
        let spoken = auto ? CountdownPill.words(summary: c.summary, left: Int(total)).spoken : ConfirmPill.words(summary: c.summary).spoken
        Announcer.shared.announce(spoken, high: true)
        if !auto { chime() }
        onCountdown?(spoken)
    }

    /// A click on No or Yes: only on a question that has been up for 0.4 s and still has time, so a click meant for
    /// the one before, or for the moment it runs out, never answers it.
    public func tapConfirm(_ approved: Bool, at time: Double = BuddyModel.now) {
        guard let c = confirm else { return }
        if c.auto {  // a countdown has no Yes, and Stop works at once
            if !approved { answerConfirm(false) }
            return
        }
        guard time - c.start >= 0.4, c.remaining(at: time) > 0 else { return }
        answerConfirm(approved)
    }

    public func answerConfirm(_ approved: Bool, reason: String? = nil) {
        guard let c = confirm else { return }
        confirm = nil
        answerReason = reason
        onConfirm?(c.id, approved)
        answerReason = nil
        set(state: approved ? .working : .idle)
        if !queued.isEmpty {
            let n = queued.removeFirst()
            show(id: n.id, summary: n.summary, countdown: n.countdown, auto: n.auto, detail: n.detail)
            confirm?.laidOut = pillRect != nil  // the pill stays where it was; a same-sized one reports nothing new
        }
    }

    /// Stop and Esc: the question on the screen and every one waiting behind it are answered no.
    public func declineAll() { while confirm != nil { answerConfirm(false) } }

    /// The engine moved on (its own stop or time-out) or the connection went: nothing is waiting for an answer.
    public func dropConfirm() {
        guard confirm != nil else { return }
        queued = []
        confirm = nil
        set(state: .idle)
    }

    public func hoverConfirm(_ inside: Bool) {
        guard var c = confirm, !c.auto else { return }
        let t = Self.now
        if inside, c.hoverStart == nil { c.hoverStart = t }
        if !inside, let h = c.hoverStart { c.pausedFor += t - h; c.hoverStart = nil }
        confirm = c
    }

    public func setMicLevel(_ level: Double) {
        rawLevel = min(1, max(0, level))
        if rawLevel > 0.03 { lastSound = Self.now }
        onWake?()
    }

    public func draw(_ i: Ink) {
        ink.append(i)
        if ink.count > 24 { ink.removeFirst(ink.count - 24) }
        clickMonitor = clickMonitor ?? NSEvent.addGlobalMonitorForEvents(matching: .leftMouseDown) { [weak self] _ in
            self?.tick(at: Displays.pointer)
        }
    }

    private var clickMonitor: Any?

    deinit { clickMonitor.map(NSEvent.removeMonitor) }

    /// He clicked a mark, so he did that step: it goes and the others stay.
    func tick(at p: CGPoint) {
        if ink.contains(where: { $0.rect.contains(p) }) { ink.removeAll { $0.rect.contains(p) } }
    }

    /// `clear`, and Esc: every drawing goes at once.
    public func clearInk() {
        if !ink.isEmpty { ink.removeAll() }
        holdUntil = nil
        aimPoint = nil
    }

    /// While set and in the future, the companion stays where it landed
    /// instead of following the pointer (a Guide point).
    public private(set) var holdUntil: Double?

    /// Where the companion waits, set by `aim(at:)`, instead of following the pointer.
    public private(set) var aimPoint: CGPoint?

    /// Guide: fly to a target and stay there for `hold` seconds. The user's
    /// real pointer never moves: only the overlay does.
    public func point(to target: CGPoint, hold: Double = BuddyModel.guideHoldSeconds) {
        guard companion else { return }
        fly(to: target)
        holdUntil = Self.now + hold + (flight?.duration ?? 0)
    }

    /// Glide to a point and wait there. nil lets go: the companion follows the
    /// pointer again. While a click waits for its landing the glide waits too,
    /// so the companion keeps showing where the click goes. The real pointer never moves.
    public func aim(at target: CGPoint?) {
        guard companion else { return }
        aimPoint = target
        if landing.isEmpty { glideToAim() }
    }

    private func glideToAim() {
        guard let a = aimPoint, hypot(a.x - pose.tip.x, a.y - pose.tip.y) >= Theme.Buddy.jumpDistance else { return }
        fly(to: a)  // clears the aim point
        aimPoint = a
    }

    /// Fly the tip to a global point; `then` runs once, on landing (the click).
    /// A target closer than `Theme.Buddy.jumpDistance`, or Reduce Motion, jumps there.
    public func fly(to target: CGPoint, then: (() -> Void)? = nil) {
        let t = Self.now
        holdUntil = nil
        aimPoint = nil
        if !companion {  // nothing to watch fly: the action runs now, its mark at the place
            clickRipple(at: target)
            then?()
            return
        }
        let near = hypot(target.x - pose.tip.x, target.y - pose.tip.y) < Theme.Buddy.jumpDistance
        if Theme.Motion.reduce || near {
            pose.tip = target
            flight = nil
            if let then { landing.append((t + (Theme.Motion.reduce ? Theme.Buddy.reducedLanding : 0), then)) }
            return
        }
        flight = Flight.plan(from: pose.tip, to: target, at: t)
        if let then, let f = flight { landing.append((f.startTime + f.duration, then)) }
    }

    public func clickRipple(at p: CGPoint) { ripple = (p, Self.now) }

    /// Brackets close on what an action is about to press; one at a time, a small target gets a box worth looking at.
    public func lockOn(_ target: CGRect) {
        let r = target.insetBy(dx: min(0, (target.width - 28) / 2), dy: min(0, (target.height - 28) / 2))
        ink.removeAll { $0.shape == "lock" }
        draw(.init(shape: "lock", rect: r, color: Theme.Palette.canopy, until: Self.now + Self.lockSeconds, fade: 0.25))
    }
    static let lockSeconds = 0.7

    // MARK: - Frame step

    public func advance(pointer: CGPoint, now t: Double = BuddyModel.now) {
        let dt = lastAdvance == 0 ? 1.0 / 60 : min(0.05, t - lastAdvance)
        lastAdvance = t
        var p = pose
        stepMicLevel(dt)
        moveTip(&p, pointer: pointer, t: t, dt: dt)
        // landing callbacks
        if !landing.isEmpty {
            let due = landing.filter { $0.0 <= t }
            landing.removeAll { $0.0 <= t }
            due.forEach { $0.1() }
        }
        // error shake: 3 cycles, 6 pt, 0.4 s
        if let e = errorStart, t - e < 0.4, !Theme.Motion.reduce {
            p.shake = 6 * sin((t - e) / 0.4 * 3 * 2 * .pi) * (1 - (t - e) / 0.4)
        } else {
            p.shake = 0
        }
        expireTimers(t)
        runCountdown(dt: dt, at: t)
        repairSight(dt: dt)
        // Time only moves while something animates, so a still companion publishes nothing.
        if animating(at: t) { p.time = t }
        if p != pose { pose = p }
        if flight == nil, landing.isEmpty { glideToAim() }  // an aim that came during a flight
    }

    private func stepMicLevel(_ dt: Double) {
        // 40 ms attack, 180 ms release
        let tau = rawLevel > micLevel ? 0.04 : 0.18
        let lv = micLevel + (rawLevel - micLevel) * (1 - exp(-dt / tau))
        // a step too small to show snaps to the target, or the gap never closes and the timer never rests
        let next = abs(lv - micLevel) <= 0.002 ? rawLevel : lv
        if next != micLevel { micLevel = next }
    }

    /// The tip: along the flight, or the spring toward the pointer (settles exactly on it).
    private func moveTip(_ p: inout Pose, pointer: CGPoint, t: Double, dt: Double) {
        springing = false
        guard companion else { return }  // nothing draws the tip, so a moved pointer must not republish the overlay
        if let f = flight {
            let pz = f.pose(at: t)
            p.tip = pz.point
            p.tilt = pz.tilt
            p.scale = pz.scale
            p.trail = f.trail(at: t).enumerated().map { TrailDot(id: $0.offset, point: $0.element.0, size: $0.element.1, alpha: $0.element.2) }
            if f.finished(at: t) {
                flight = nil
                p.trail = []
                p.tilt = 0
                p.scale = 1
                clickRipple(at: f.end)
            }
        } else if followPointer && aimPoint == nil && state != .working && state != .waiting && !(holdUntil.map { t < $0 } ?? false) {
            // Critically-damped-ish spring toward pointer + rest offset.
            let target = CGPoint(x: pointer.x + Theme.Buddy.restOffset.width, y: pointer.y + Theme.Buddy.restOffset.height)
            let k = 120.0, damp = 2 * sqrt(k) * 0.72
            let ax = k * (target.x - p.tip.x) - damp * velocity.x
            let ay = k * (target.y - p.tip.y) - damp * velocity.y
            velocity = CGPoint(x: velocity.x + ax * dt, y: velocity.y + ay * dt)
            p.tip = CGPoint(x: p.tip.x + velocity.x * dt, y: p.tip.y + velocity.y * dt)
            p.trail = []
            if hypot(target.x - p.tip.x, target.y - p.tip.y) < 0.05 && hypot(velocity.x, velocity.y) < 0.05 {
                p.tip = target
                velocity = .zero
            } else {
                springing = true
            }
        }
    }

    private func notDone(at t: Double, reason: String? = nil) {
        if confirm?.auto == true { onCountdown?(Self.notShown) }  // he may not see the bubble: say it
        answerConfirm(false, reason: reason)
        bubble = Bubble(text: "Not done", style: .notice, start: t)
        Announcer.shared.announce("Not done")
    }

    /// A countdown runs only while he can see it: its pill drawn on an awake, unlocked screen, the session live.
    /// Losing sight of it after it began, never finding it, or taking far too long all mean no.
    private func runCountdown(dt: Double, at t: Double) {
        guard var c = confirm, c.auto else { return }
        let seeing = isSeen(c)
        c.waited += dt
        c.unseen = seeing ? 0 : c.unseen + dt
        let lost = !seeing && (c.seen > 0 || c.unseen > 3)
        if !sessionLive() || lost || c.waited > c.total + 5 {
            return notDone(at: t, reason: lost && screenAwake(sightDisplay) ? Self.notShownReason : nil)  // a locked screen is not a fault
        }
        if seeing && !deaf() { c.seen += dt }
        confirm = c
        if c.seen >= c.total - 0.001 { answerConfirm(true) }
    }

    private func expireTimers(_ t: Double) {
        if let r = stateReset, t > r {
            stateReset = nil
            if let h = heldLabel { set(state: h.state, text: h.text) } else { set(state: .idle, text: "") }
        }
        if let b = bubble, b.expired(at: t) { bubble = nil }
        if let c = confirm, !c.auto, c.remaining(at: t) <= 0 { notDone(at: t) }  // time-out means no
        if let c = confirm, !c.auto, !c.cuedAgain, t - c.start >= Self.cueAgainAfter {  // once more, in case he missed it
            confirm?.cuedAgain = true
            chime()
        }
        if ink.contains(where: { $0.until < t }) { ink.removeAll { $0.until < t } }
        if let h = holdUntil, t >= h { holdUntil = nil; velocity = .zero }
        if let r = ripple, t - r.time > 0.6 { ripple = nil }
        if let b = burstStart, t - b > 0.7 { burstStart = nil }
    }
}

/// VoiceOver announcements, throttled to one per 1.5 s (high priority skips the throttle).
public final class Announcer {
    public static let shared = Announcer()
    var last: Double = 0
    public func announce(_ text: String, high: Bool = false) {
        let t = CACurrentMediaTime()
        guard high || t - last > 1.5 else { return }
        last = t
        let priority: NSAccessibilityPriorityLevel = high ? .high : .medium
        NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested,
                             userInfo: [.announcement: text, .priority: priority.rawValue])
    }
}
