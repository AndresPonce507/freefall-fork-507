import AppKit
import ApplicationServices
import Foundation
import FreefallCore

extension Executor {
    // MARK: element commands (press #N, type #N "...", focus #N)

    /// Act on an element of an `ax.elements` table. Refuses an element that
    /// is not in the target app (`off_target_element`) and one whose role,
    /// name or frame changed since the table was sent (`stale_target`).
    /// Dry-run only re-reads it. Otherwise the AX action comes first; when the
    /// element has none, the command falls back to a click or typed keys at
    /// the element (the same path, and checks, as pixel commands).
    /// On the whole screen `front` is the app the list was read from; the press goes to that process only while it is
    /// still the app in front (Freefall's own window in front changes nothing).
    public func executeElement(_ cmd: Command, node: AXNode, expected: ElementSnapshot, mapping: Mapping?, front: pid_t? = nil,
                                live: () -> Bool = { true }, mayMove: Bool = false, read: (AXNode) -> ElementSnapshot? = ElementReader.snapshot,
                                topFrame: ((CGPoint) -> CGRect?)? = nil) -> ExecOutcome {
        func fail(_ why: String, _ detail: String? = nil) -> ExecOutcome {
            ExecOutcome(ok: false, error: why, via: "none", observed: detail.map { ["detail": $0] } ?? [:])
        }
        if mode == .guide && !cmd.isGuideSafe { return fail(Self.guideRefusal) }
        guard let pid = targetApp == nil ? front : Apps.find(targetApp ?? "")?.processIdentifier else { return fail("no_target_app") }
        guard expected.pid == pid, node.pid == pid else { return fail("off_target_element") }
        func behind() -> Bool { targetApp == nil && frontmostPID().map { $0 != pid && $0 != ownPID } != false }
        if behind() { return fail("off_target_element", "the app is no longer in front") }
        let now = read(node)
        if !live() { return fail("stopped") }
        if let why = ElementCheck.changed(mayMove ? Self.unmoved(expected, now) : expected, now) { return fail("stale_target", why) }
        guard let now else { return fail("stale_target", "element gone") }
        let center = ElementCheck.aim(expected, now).map { CGPoint(x: $0.x, y: $0.y) }
        if case .pointElement = cmd {
            // Re-read and checked like any element line; then only shown.
            var out = ExecOutcome(ok: true, via: "overlay", postedAt: clock.now(), observed: node.summary, cursor: center)
            if now.frame.count == 4 { out.area = CGRect(x: now.frame[0], y: now.frame[1], width: now.frame[2], height: now.frame[3]) }
            return out
        }
        if case .focusElement = cmd {} else if !now.enabled { return fail("element_disabled") }
        if mode == .dryRun {
            return ExecOutcome(ok: true, via: "dry-run", postedAt: clock.now(), observed: node.summary, cursor: center)
        }
        if behind() { return fail("off_target_element", "the app is no longer in front") }
        if !held.isEmpty && lastPID != pid {
            releaseAll()
            return fail("target_changed")
        }
        lastPID = pid
        let app = AXNode.application(pid: pid)
        let t = clock.now()

        func focus() -> Bool {
            guard Self.focusAtEnd(FocusTarget(node)) else { return false }
            lastFocused = node
            return true
        }
        // The pixel path at the element's centre, for elements without the AX action.
        func atCenter() -> ExecOutcome {
            guard live() else { return fail("stopped") }
            guard let p = center else { return fail("no_frame_mapping") }
            // The click goes to this app's own window at that point: not out of its window, not under another app's banner.
            guard case .app(let owner) = ownerAt(p), owner == pid else { return fail("stale_target", "covered") }
            // What is on top at the centre must be this element: a banner over a row takes no click.
            let top = topFrame?(p) ?? AXNode.application(pid: pid).elementOrDeepest(at: p)?.frame
            if let top, !CGRect(x: now.frame[0], y: now.frame[1], width: now.frame[2], height: now.frame[3]).insetBy(dx: -1, dy: -1).contains(top) {
                return fail("stale_target", "covered")
            }
            // A one-pixel mapping on the element's own point: no newer frame decides where it lands.
            let m = Mapping(shotW: 1, shotH: 1, display: DisplayGeometry(id: 0, x: p.x - 0.5, y: p.y - 0.5, widthPt: 1, heightPt: 1, scale: 1))
            return execute(.click(x: 0, y: 0, button: .left, count: 1), mapping: m)
        }

        switch cmd {
        case .pressElement:
            if node.isText {
                if focus() { return ExecOutcome(ok: true, via: "ax-focus", postedAt: t, observed: node.summary, cursor: center) }
            } else if node.actions.contains(kAXPressAction), let obs = Self.pressed(node, kAXPressAction) {
                return ExecOutcome(ok: true, via: "ax-press", postedAt: t, observed: obs, cursor: center)
            }
            return atCenter()
        case .focusElement:
            if focus() { return ExecOutcome(ok: true, via: "ax-focus", postedAt: t, observed: node.summary, cursor: center) }
            return atCenter()
        case .typeElement(_, let text):
            var out = typeIntoElement(text, pid: pid, mapping: mapping, live: live, focus: focus,
                                      axInsert: { self.axType(text, app: app, planned: []) },
                                      clickCenter: { atCenter() })
            if out.ok { out.cursor = center }
            return out
        default:
            return fail("bad_command: not an element command")
        }
    }

    /// The listed element with the origin it has now: a move alone is not a stale element (`aim` follows it), but only for a name
    /// no other element of the table shares (`mayMove`): a reused row cell keeps its name and size and shows another item.
    static func unmoved(_ then: ElementSnapshot, _ now: ElementSnapshot?) -> ElementSnapshot {
        guard let now, then.frame.count == 4, now.frame.count == 4 else { return then }
        var out = then
        out.frame[0...1] = now.frame[0...1]
        return out
    }

    /// `type #N`: focus the field (or click it), insert the text through AX,
    /// else fall back to key events. In drive mode key events go to the
    /// system, that is to the frontmost app, and AX focus does not bring the
    /// target forward, so the fallback runs only while the target is
    /// frontmost: if it is not, the element's centre is clicked (the pixel
    /// path, with its window checks) and the target must then be frontmost,
    /// otherwise nothing is typed (`off_target_element`). Background mode
    /// posts keys to the target's pid, so it needs no such check.
    func typeIntoElement(_ text: String, pid: pid_t, mapping: Mapping?, live: () -> Bool = { true },
                         focus: () -> Bool, axInsert: () -> ExecOutcome?, clickCenter: () -> ExecOutcome) -> ExecOutcome {
        let stopped = ExecOutcome(ok: false, error: "stopped", via: "none")
        var clicked = false
        if !focus() {
            let c = clickCenter()
            guard c.ok else { return c }
            clicked = true
        }
        guard live() else { return stopped }
        if let out = axInsert() { return out }
        if mode == .drive && frontmostPID() != pid {
            if !clicked {
                let c = clickCenter()
                guard c.ok else { return c }
            }
            guard waitFrontmost(pid) else {
                return ExecOutcome(ok: false, error: "off_target_element", via: "none",
                                   observed: ["detail": "target app is not frontmost; keys would reach another app"])
            }
        }
        guard live() else { return stopped }
        let prevPreferAX = preferAX
        preferAX = false
        defer { preferAX = prevPreferAX }
        return execute(.type(text: text), mapping: mapping)  // keys to the focused field
    }

    func waitFrontmost(_ pid: pid_t) -> Bool {
        let deadline = Date().addingTimeInterval(frontmostWait)
        while true {
            if frontmostPID() == pid { return true }
            if Date() >= deadline { return false }
            usleep(20_000)
        }
    }
}
