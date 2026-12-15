import CoreGraphics
import Foundation
import FreefallCore

/// Listen-only CGEventTap: tells the session when the user touches the mouse
/// or keyboard (stop, NACK) and when Esc is pressed twice (stop everything).
/// It never modifies or blocks events. Events Freefall posts carry
/// `Freefall.eventTag` and are ignored.
public final class UserInputTap {
    public var onDecision: ((InputArbiter.Decision, ObservedInput) -> Void)?
    /// Every Esc the user presses (not ours): stops speech and clears ink.
    public var onEscape: (() -> Void)?
    /// Whether commands are in flight (user input interrupts only then).
    public var agentBusy: () -> Bool = { false }
    public private(set) var arbiter = InputArbiter()
    public private(set) var error: String?
    let clock: SessionClock
    var tap: CFMachPort?
    var source: CFRunLoopSource?
    var motionTap: CFMachPort?
    var motionSource: CFRunLoopSource?
    private(set) var watchingMotion = false
    private var motionRefusalLogged = false
    /// Builds one listen-only tap for a mask; tests hand in a port of their own.
    var makeTap: (CGEventMask) -> CFMachPort? = { _ in nil }
    var log: (String) -> Void = { NSLog("Freefall: %@", $0) }

    public init(clock: SessionClock) {
        self.clock = clock
        makeTap = { [unowned self] in self.systemTap($0) }
    }

    private static func mask(_ types: [CGEventType]) -> CGEventMask {
        types.reduce(CGEventMask(0)) { $0 | (CGEventMask(1) << $1.rawValue) }
    }

    /// Keys (Esc), clicks and scrolls: heard always, by a tap that is built once.
    static let keyMask = mask([.keyDown, .keyUp, .flagsChanged, .leftMouseDown, .rightMouseDown, .otherMouseDown, .leftMouseUp, .scrollWheel])
    /// Mouse moves and drags fire all day: a second tap hears them only while a task runs.
    static let motionMask = mask([.mouseMoved, .leftMouseDragged, .rightMouseDragged])

    /// Reduce a CGEvent to what the arbiter needs. Pure; tests feed synthetic events.
    public static func observe(_ type: CGEventType, _ event: CGEvent, time: Double) -> ObservedInput? {
        let kind: ObservedInput.Kind
        switch type {
        case .keyDown: kind = .keyDown
        case .keyUp: kind = .keyUp
        case .flagsChanged: kind = .flagsChanged
        case .leftMouseDown, .rightMouseDown, .otherMouseDown: kind = .mouseDown
        case .leftMouseUp, .rightMouseUp, .otherMouseUp: kind = .mouseUp
        case .mouseMoved: kind = .mouseMove
        case .leftMouseDragged, .rightMouseDragged, .otherMouseDragged: kind = .mouseDrag
        case .scrollWheel: kind = .scroll
        default: return nil
        }
        let isKey = kind == .keyDown || kind == .keyUp || kind == .flagsChanged
        let code = (kind == .keyDown || kind == .keyUp) ? UInt16(event.getIntegerValueField(.keyboardEventKeycode)) : nil
        let p = isKey ? nil : Optional(event.location)
        return ObservedInput(kind: kind, keyCode: code, userData: event.getIntegerValueField(.eventSourceUserData), time: time,
                             x: p.map { Double($0.x) }, y: p.map { Double($0.y) })
    }

    /// How much pointer motion counts as the user taking over.
    public var tolerance: PointerTolerance = .standard {
        didSet { arbiter.apply(tolerance) }
    }

    /// Feed one event through the arbiter (also used by tests).
    @discardableResult
    public func handle(_ input: ObservedInput) -> InputArbiter.Decision {
        if input.kind == .keyDown, input.keyCode == 53, !input.isOurs { onEscape?() }
        let d = arbiter.observe(input, agentBusy: agentBusy())
        if d != .ignore { onDecision?(d, input) }
        return d
    }

    public func resetKillSwitch() { arbiter.killSwitch.reset() }

    /// Install on the main run loop. Needs Accessibility or Input Monitoring;
    /// returns false (and sets `error`) when the system refuses.
    @discardableResult
    public func start() -> Bool {
        guard let t = makeTap(Self.keyMask) else {
            error = "cannot create the input tap (grant Accessibility or Input Monitoring)"
            return false
        }
        stop()
        tap = t
        source = attach(t)
        if watchingMotion { setMotionTap(true) }
        return true
    }

    /// Hear mouse moves and drags (a task is running) or stop hearing them.
    /// Only the motion tap comes and goes; the tap that hears Esc is never replaced.
    public func watchMotion(_ on: Bool) {
        watchingMotion = on
        if tap != nil { setMotionTap(on) }
    }

    private func setMotionTap(_ on: Bool) {
        guard on != (motionTap != nil) else { return }
        if on {
            guard let t = makeTap(Self.motionMask) else {
                if !motionRefusalLogged { log("mouse-move tap refused; Esc, keys and clicks are still heard") }
                motionRefusalLogged = true
                return
            }
            motionTap = t
            motionSource = attach(t)
        } else {
            detach(motionTap, motionSource)
            motionTap = nil
            motionSource = nil
        }
    }

    private func systemTap(_ mask: CGEventMask) -> CFMachPort? {
        let cb: CGEventTapCallBack = { _, type, event, refcon in
            guard let refcon else { return Unmanaged.passUnretained(event) }
            let me = Unmanaged<UserInputTap>.fromOpaque(refcon).takeUnretainedValue()
            if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
                for t in [me.tap, me.motionTap].compactMap({ $0 }) { CGEvent.tapEnable(tap: t, enable: true) }
            } else if let o = UserInputTap.observe(type, event, time: me.clock.now()) {
                me.handle(o)
            }
            return Unmanaged.passUnretained(event)
        }
        return CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
                                 eventsOfInterest: mask, callback: cb, userInfo: Unmanaged.passUnretained(self).toOpaque())
    }

    private func attach(_ t: CFMachPort) -> CFRunLoopSource? {
        let s = CFMachPortCreateRunLoopSource(nil, t, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), s, .commonModes)
        CGEvent.tapEnable(tap: t, enable: true)
        return s
    }

    private func detach(_ t: CFMachPort?, _ s: CFRunLoopSource?) {
        if let t { CGEvent.tapEnable(tap: t, enable: false); CFMachPortInvalidate(t) }
        if let s { CFRunLoopRemoveSource(CFRunLoopGetMain(), s, .commonModes) }
    }

    public func stop() {
        detach(tap, source)
        detach(motionTap, motionSource)
        tap = nil
        source = nil
        motionTap = nil
        motionSource = nil
    }
}
