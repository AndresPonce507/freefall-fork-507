import AppKit
import ApplicationServices
import Foundation
import FreefallCore

/// What a page shows now: every piece of it (headings, links, images, text, rows) as a rectangle in points, in reading order
/// (`.null` when unreadable), and its scroll bar's value when it has one. A browser parks what is out of view at the page's edge.
struct ScrollReading {
    var pieces: [CGRect] = []
    var bar: Double?
    var isEmpty: Bool { pieces.isEmpty && bar == nil }
}

/// The page a scroll acts on, as far as accessibility shows it.
struct ScrollSpot {
    /// The page's rectangle (Quartz points); nil when it could not be found.
    var frame: CGRect?
    var look: () -> ScrollReading
    /// True when the page cannot go further that way; nil when that cannot be told.
    var atEnd: (_ down: Bool) -> Bool?
    /// Moves the page one step with no event (the bar, a scroll-by-page action, or scrolling a piece past the fold into view);
    /// false when the app offers none.
    var step: (_ down: Bool, _ lines: Int) -> Bool
}

/// What a scroll touches outside the executor, so tests swap it out.
struct ScrollEnv {
    var spot: (pid_t, CGPoint) -> ScrollSpot = { ScrollSpot.live(pid: $0, near: $1) }
    var stack: (pid_t) -> [StackedWindow] = { Executor.liveStack(pid: $0) }
    var warp: (CGPoint) -> Void = { CGWarpMouseCursorPosition($0) }
    var sleep: (Double) -> Void = { usleep(UInt32($0 * 1_000_000)) }
    /// A page is first looked at after `first` seconds (a notch is posted in 8 ms and most pages show it by then), then every `poll` seconds
    /// until it is seen moved, for at most `settle` seconds.
    var first = 0.03
    var poll = 0.1
    var settle = 1.2
}

/// What a look at the page said: it moved, it did not, or nobody can tell. The counts say how it was judged.
enum ScrollVerdict { case moved, still, unchecked }

struct ScrollJudgement {
    var verdict = ScrollVerdict.unchecked
    /// Pieces really in view before and after, and how many of them moved the scroll's way.
    var before = 0, after = 0, movers = 0
    func text(ms: Int) -> String { "in view \(before) before, \(after) after, \(movers) moved, \(ms) ms" }
}

extension Executor {
    /// Every on-screen window that can take a click for `pid`, front to back, Freefall's own included when they take clicks.
    static func liveStack(pid: pid_t) -> [StackedWindow] {
        guard let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            return []
        }
        let own = OwnWindows.snapshot()
        let me = ProcessInfo.processInfo.processIdentifier
        return clickStack(info, target: pid, own: me, ownClickThrough: own.clickThrough, ownTakingClicks: own.takingClicks)
    }

    /// Who a command goes to. A scroll whose point is on a menu bar, the Dock, a floating panel or no window goes to the app
    /// in front (never Freefall); with a target app it always goes to the target.
    func pidFor(_ cmd: Command, at point: CGPoint?) -> pid_t? {
        guard case .scroll = cmd, targetApp == nil else { return targetPID(at: point) }
        if let p = point, case .app(let pid) = ownerAt(p) { return pid }
        return targetPID(at: nil)
    }

    /// Chrome ignores a scroll posted to its process, so a scroll goes to the system stream only while the app is in front and its
    /// own window is on top at the point (never another app's, never Freefall's popover); else the app's scroll bar moves.
    /// Either way the page is looked at again after a beat: no movement means one try the other way, then at the end of the
    /// page it says so, anywhere else it fails with `no_effect`.
    func scrolled(planned: [OSEvent], pid: pid_t, cursor: CGPoint?) -> ExecOutcome {
        guard let ev = planned.first(where: { $0.kind == .scroll }) else {
            return ExecOutcome(ok: false, error: "bad_command: no scroll", via: "none", planned: planned, cursor: cursor)
        }
        let saved = CGPoint(x: pointerLocation().x, y: pointerLocation().y)
        let given = cursor ?? saved
        let spot = scroll.spot(pid, given)
        // A point off the page (tab strip, menu bar, another app) scrolls the middle of the page instead.
        let aim = spot.frame.map { $0.contains(given) ? given : CGPoint(x: $0.midX, y: $0.midY) } ?? given
        var at = ev
        at.x = Double(aim.x)
        at.y = Double(aim.y)
        let clear = frontmostPID() == pid
            && CaptureSource.offTarget([at], stack: scroll.stack(pid), pointer: (Double(saved.x), Double(saved.y))) == nil
        let down = ev.dy < 0, vertical = ev.dy != 0
        var pointerMayHaveMoved = false
        openStop.arm()  // a Stop from now on ends the watch and the second way
        defer {  // the system stream may carry the pointer to the page: back it goes, unless he has taken it since
            let now = pointerLocation()
            if pointerMayHaveMoved && aim != saved && hypot(now.x - Double(aim.x), now.y - Double(aim.y)) <= 2 { scroll.warp(saved) }
        }

        let before = spot.look()
        var ways: [(via: String, run: () throws -> Bool)] = []
        if clear { ways.append(("hid-events", { pointerMayHaveMoved = true; try self.postAll(Self.chunks(at), to: .system); return true })) }
        ways.append(("ax-scroll", { spot.step(down, abs(ev.dy)) }))
        var last: String?, judged = ""
        let t = clock.now()
        for way in ways {
            if openStop.isStopped { return ExecOutcome(ok: false, error: "stopped", via: last ?? "none", planned: planned, cursor: cursor) }
            do { guard try way.run() else { continue } } catch { return ExecOutcome(ok: false, error: "\(error)", via: way.via, planned: planned, cursor: cursor) }
            last = way.via
            let (j, ms) = watch(spot, before: before, down: vertical ? down : nil)
            judged = j.text(ms: ms)
            if j.verdict != .still {  // seen moving, or nothing to compare: it went out, and nobody can say it did not land
                return ExecOutcome(ok: true, via: way.via, postedAt: t, observed: ["moved": j.verdict == .moved ? "yes" : "unchecked", "judged": judged],
                                   planned: planned, cursor: aim)
            }
        }
        guard let via = last else {
            let why = clear ? "this app has no scroll bar to move" : "the app is behind other windows and has no scroll bar to move"
            return ExecOutcome(ok: false, error: "no_effect: \(why)", via: "none", planned: planned, cursor: cursor)
        }
        if vertical, spot.atEnd(down) == true {
            return ExecOutcome(ok: true, via: via, postedAt: t, observed: ["moved": "no", "reply": down ? "Already at the bottom" : "Already at the top", "judged": judged],
                               planned: planned, cursor: aim)
        }
        return ExecOutcome(ok: false, error: "no_effect: the page did not move", via: via, observed: ["moved": "no", "judged": judged], planned: planned, cursor: cursor)
    }

    /// One scroll as several events of at most 5 lines a few milliseconds apart: what Chrome is known to take, and smoother to see.
    static func chunks(_ e: OSEvent, maxLines: Int = 5, gapMs: Int = 8) -> [OSEvent] {
        var out: [OSEvent] = [], dy = e.dy, dx = e.dx
        while dy != 0 || dx != 0 {
            var c = e
            c.dy = max(-maxLines, min(maxLines, dy))
            c.dx = max(-maxLines, min(maxLines, dx))
            dy -= c.dy
            dx -= c.dx
            out += [c, OSEvent(.sleep, ms: gapMs)]
        }
        return Array(out.dropLast())
    }

    /// Looks at the page after `first` seconds, then every `poll` seconds until it is judged moved, for at most `settle` seconds, so a page that moved at
    /// once answers at once and a slow one is not given up on (nor scrolled a second way) too soon. Nothing to compare: no wait.
    func watch(_ spot: ScrollSpot, before: ScrollReading, down: Bool?) -> (ScrollJudgement, ms: Int) {
        guard !before.isEmpty else { return (ScrollJudgement(), 0) }
        let start = clock.now(), polls = max(1, Int((scroll.settle / scroll.poll).rounded(.up))) + 1
        var j = ScrollJudgement(), n = 0, slept = 0.0
        repeat {
            let wait = n == 0 ? scroll.first : scroll.poll
            scroll.sleep(wait)
            slept += wait
            n += 1
            j = Self.judge(before, spot.look(), page: spot.frame ?? .infinite, down: down)
        } while j.verdict != .moved && n < polls && clock.now() - start < scroll.settle && !openStop.isStopped
        return (j, Int((max(slept, clock.now() - start) * 1000).rounded()))
    }

    /// Did the page move the scroll's way (down: pieces rise; no direction: any way)? Only pieces really in view count, before or
    /// after; one parked at the edge says nothing. It takes 2 of them moving by a similar distance, or crossing the edge the right
    /// way (so a lone ticker is not enough, and a bar of fixed links beside two paragraphs is), or one piece as tall as most of the
    /// page (a chart) shifted whole. With fewer than 4 pieces in view and no bar, "did not move" cannot be told from a page that is
    /// hard to read: unchecked.
    static func judge(_ before: ScrollReading, _ after: ScrollReading, page: CGRect, down: Bool?) -> ScrollJudgement {
        var j = ScrollJudgement()
        guard !before.isEmpty, !after.isEmpty else { return j }
        j.before = before.pieces.filter { ScrollSpot.shows($0, page) }.count
        j.after = after.pieces.filter { ScrollSpot.shows($0, page) }.count
        let bars = before.bar != nil && after.bar != nil
        if let b = before.bar, let a = after.bar, abs(a - b) > 0.0001, down.map({ $0 == (a > b) }) ?? true {
            j.verdict = .moved
            return j
        }
        var near: [Double] = [], crossed = 0, seen = 0, tall = false
        for (b, a) in zip(before.pieces, after.pieces) {
            guard !b.isNull, !a.isNull else { continue }  // unreadable (the browser rebuilt its tree): says nothing
            tall = tall || down.map { shiftedWhole(b, a, page: page, down: $0) } ?? false
            guard ScrollSpot.shows(b, page) || ScrollSpot.shows(a, page) else { continue }
            seen += 1
            let d = down.map { Double($0 ? b.minY - a.minY : a.minY - b.minY) } ?? Double(max(abs(a.minY - b.minY), abs(a.minX - b.minX)))
            guard d > 0.5 else { continue }
            if ScrollSpot.shows(b, page) && ScrollSpot.shows(a, page) { near.append(d) } else { crossed += 1 }
        }
        let median = near.sorted()[safe: near.count / 2] ?? 0
        j.movers = near.filter { abs($0 - median) <= max(2, median / 4) }.count + crossed
        let moved = tall || j.movers >= 2
        j.verdict = moved ? .moved : (seen < 4 && !bars ? .unchecked : .still)
        j.movers += tall && j.movers == 0 ? 1 : 0
        return j
    }

    /// A piece that fills half the page or more, moved whole the scroll's way (both edges by the same distance).
    static func shiftedWhole(_ b: CGRect, _ a: CGRect, page: CGRect, down: Bool) -> Bool {
        guard !b.isNull, !a.isNull, max(b.intersection(page).height, a.intersection(page).height) * 2 >= page.height else { return false }
        let top = Double(down ? b.minY - a.minY : a.minY - b.minY), bottom = Double(down ? b.maxY - a.maxY : a.maxY - b.maxY)
        return top > 0.5 && abs(top - bottom) <= 2
    }
}

private extension Array {
    subscript(safe i: Int) -> Element? { indices.contains(i) ? self[i] : nil }
}

extension ScrollSpot {
    static let pieceRoles: Set<String> = ["AXHeading", "AXLink", "AXImage", "AXStaticText", "AXRow"]
    static let walkMax = 2500, walkBudget = 0.3
    /// How far a browser line goes (measured on Chrome: 5 lines, 122 points), to size a step in pieces.
    static let pointsPerLine = 24.0
    /// A piece closer than this to the page's edge may be parked there (Chrome clamps what is out of view).
    static let edge = 10.0

    /// A piece really in view: readable, tall enough, and not parked at the page's edge.
    static func shows(_ r: CGRect, _ page: CGRect) -> Bool {
        !r.isNull && r.height > 4 && r.minY > page.minY + edge && r.minY < page.maxY - edge
    }

    /// With no bar, down is at its end when the page's last piece shows (a parked one does not); up cannot be told, since a fixed
    /// header is the first piece whatever the page does.
    static func endShows(_ pieces: [CGRect], _ page: CGRect, down: Bool) -> Bool? {
        guard down, let last = pieces.last(where: { !$0.isNull }) else { return nil }
        return shows(last, page)
    }

    /// The piece to scroll into view for one step: down, the piece as many places past the first one parked below the fold as the
    /// step is worth in pieces of the page; up, the same above the fold. Nil when nothing is parked that way (the page's end).
    /// A fixed header is not counted as page, once something is parked above the fold (then it comes before every piece in view).
    static func stepTarget(_ pieces: [CGRect], page: CGRect, down: Bool, lines: Int) -> Int? {
        func parked(_ i: Int, below: Bool) -> Bool {
            let r = pieces[i]
            return !r.isNull && r.height > 4 && (below ? r.minY >= page.maxY - edge : r.minY <= page.minY + edge)
        }
        let after = pieces.indices.first { parked($0, below: false) } ?? -1
        let inView = pieces.indices.filter { $0 > after && shows(pieces[$0], page) }.count
        let places = max(1, Int((Double(lines) * pointsPerLine / Double(page.height) * Double(inView)).rounded()))
        let anchor = down ? pieces.indices.first { parked($0, below: true) } : pieces.indices.last { parked($0, below: false) }
        guard let anchor else { return nil }
        return down ? min(pieces.count - 1, anchor + places - 1) : max(0, anchor - places + 1)
    }

    /// The page under `p` (its web area or scroll area), else the front window's own page.
    static func live(pid: pid_t, near p: CGPoint) -> ScrollSpot {
        let app = AXNode.application(pid: pid)
        guard let area = scrollArea(app, near: p), let frame = area.frame else {
            return ScrollSpot(frame: nil, look: { ScrollReading() }, atEnd: { _ in nil }, step: { _, _ in false })
        }
        let pieces = pieces(of: area)
        let bar = area.node("AXVerticalScrollBar")
        func barValue() -> Double? { (bar?.attr(kAXValueAttribute) as? NSNumber)?.doubleValue }
        func rects() -> [CGRect] { pieces.map { $0.frame ?? .null } }
        return ScrollSpot(
            frame: frame,
            look: { ScrollReading(pieces: rects(), bar: barValue()) },
            atEnd: { down in
                if let v = barValue() { return down ? v >= 0.999 : v <= 0.001 }
                return endShows(rects(), frame, down: down)
            },
            step: { down, lines in
                let action = down ? "AXScrollDownByPage" : "AXScrollUpByPage"
                for n in [area, bar].compactMap({ $0 }) where n.actions.contains(action) && n.perform(action) == .success { return true }
                if let bar, let v = barValue(), bar.isSettable(kAXValueAttribute) {
                    let delta = 0.1 * Double(min(4, max(1, lines / 9)))
                    return bar.set(kAXValueAttribute, NSNumber(value: min(1, max(0, v + (down ? delta : -delta)))))
                }
                // Chrome has neither: it can be asked to show a piece past the fold, and the page scrolls to it.
                guard let i = stepTarget(rects(), page: frame, down: down, lines: lines) else { return false }
                return pieces[i].perform("AXScrollToVisible") == .success
            })
    }

    static func scrollArea(_ app: AXNode, near p: CGPoint) -> AXNode? {
        var node = app.element(at: p)
        for _ in 0..<40 {
            guard let n = node else { break }
            if n.role == "AXWebArea" || n.role == "AXScrollArea" { return n }
            node = n.parent
        }
        guard let window = app.allWindows.first else { return nil }
        return AreaWalk.find(window, now: { ProcessInfo.processInfo.systemUptime }, read: { $0.roleAndChildren })
    }

    /// Every piece of the page in reading order (depth first, so the fixed header comes first and the pieces below the fold last):
    /// one bounded walk, read once.
    static func pieces(of area: AXNode) -> [AXNode] {
        var out: [AXNode] = [], stack = [area], seen = 0
        let end = ProcessInfo.processInfo.systemUptime + walkBudget
        while seen < walkMax, ProcessInfo.processInfo.systemUptime < end, let n = stack.popLast() {
            seen += 1
            if pieceRoles.contains(n.role) { out.append(n) }
            stack += n.children.reversed()
        }
        return out
    }
}

/// The scroll fallback's one walk: depth first, the first web area wins, else the first scroll area met when the 0.1 s clock
/// (or 1500 nodes) runs out. Generic, so tests walk a fake tree with an injected clock.
enum AreaWalk {
    static let budget: TimeInterval = 0.1
    static let maxNodes = 1500

    static func find<N>(_ root: N, now: () -> TimeInterval, read: (N) -> (role: String, kids: [N])) -> N? {
        let end = now() + budget
        var scroll: N?
        var stack = [root]
        var seen = 0
        while seen < maxNodes, now() < end, let n = stack.popLast() {
            seen += 1
            let (role, kids) = read(n)
            if role == "AXWebArea" { return n }
            if role == "AXScrollArea", scroll == nil { scroll = n }
            stack += kids.reversed()
        }
        return scroll
    }
}

extension AXNode {
    /// Role and children in one call, so a walk of a big tree costs half the round trips.
    var roleAndChildren: (role: String, kids: [AXNode]) {
        var out: CFArray?
        let names = [kAXRoleAttribute, kAXChildrenAttribute] as CFArray
        guard AXUIElementCopyMultipleAttributeValues(element, names, [], &out) == .success, let a = out as? [Any], a.count == 2 else { return ("", []) }
        return (a[0] as? String ?? "", (a[1] as? [Any])?.compactMap(AXBatch.node) ?? [])
    }
}
