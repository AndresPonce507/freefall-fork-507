import CoreGraphics
import Foundation

/// What the client remembers about an element when it lists it in an
/// `ax.elements` table, and reads again right before acting on it. Pure
/// value, so the stale check is testable without the Accessibility API.
public struct ElementSnapshot: Equatable, Sendable {
    public var role: String
    /// Title, description, placeholder and identifier: what the element is
    /// called. Its value (typed text, a label's text) is not part of it, so
    /// typing into a field does not make the field stale.
    public var name: String
    /// Frame in Quartz global points: x, y, w, h.
    public var frame: [Double]
    public var enabled: Bool
    public var pid: Int32
    /// The part of `frame` he sees (x, y, w, h), when a scroll area or a window cuts it; nil when all of it shows.
    public var visible: [Double]?

    public init(role: String, name: String, frame: [Double], enabled: Bool, pid: Int32, visible: [Double]? = nil) {
        self.role = role
        self.name = name
        self.frame = frame
        self.enabled = enabled
        self.pid = pid
        self.visible = visible
    }

    /// The middle of what he sees of the element: where a click lands on something visible.
    public var center: (x: Double, y: Double)? {
        let f = visible.flatMap { $0.count == 4 ? $0 : nil } ?? frame
        guard f.count == 4 else { return nil }
        return (f[0] + f[2] / 2, f[1] + f[3] / 2)
    }
}

/// One window on the screen, Quartz global points; lists of these run front to back.
public struct StackWindow: Equatable, Sendable {
    public var rect: CGRect
    public var pid: Int32
    public init(rect: CGRect, pid: Int32) {
        self.rect = rect
        self.pid = pid
    }
}

/// What of an element he can see. Pure geometry; the walk feeds it.
public enum ElementVisibility {
    /// The part of `frame` inside `clip`; nil when nothing (under a point) is left.
    public static func part(of frame: CGRect, in clip: CGRect) -> CGRect? {
        let r = frame.intersection(clip)
        return r.isNull || r.width < 1 || r.height < 1 ? nil : r
    }

    /// Where the content of a big window is: below the toolbar band, right of the sidebar band.
    /// A popover or a small panel is all content.
    public static func mainPart(of surface: CGRect) -> CGRect {
        guard surface.width > 600, surface.height > 400 else { return surface }
        let top = min(100, surface.height * 0.15), left = min(240, surface.width * 0.2)
        return CGRect(x: surface.minX + left, y: surface.minY + top, width: surface.width - left, height: surface.height - top)
    }

    /// True when a window above the one the element sits in (`surface`) holds `point`. The surface's place in the stack is the
    /// window whose rect matches it, of the app (`pid`) first, else of any owner (a Save sheet is the panel service's). A window
    /// of the app hides only when it is one of its own AX windows (`windows`): a full-screen toolbar window is not. With no match,
    /// only a window of another app that is on top hides.
    public static func hides(_ stack: [StackWindow], point: CGPoint, surface: CGRect, pid: Int32, windows: [CGRect]) -> Bool {
        guard let own = stack.firstIndex(where: { $0.pid == pid && near($0.rect, surface) }) ?? stack.firstIndex(where: { near($0.rect, surface) }) else {
            return stack.first { $0.rect.contains(point) }.map { $0.pid != pid } ?? false
        }
        return stack[..<own].contains { w in w.rect.contains(point) && (w.pid != pid || windows.contains { near($0, w.rect) }) }
    }

    /// What of `part` is not covered: all of it when its middle is free; when only the middle is, the quarter around the first free
    /// quarter-middle (a click goes there); nil when all five spots are covered.
    public static func uncovered(_ part: CGRect, hidden: (CGPoint) -> Bool) -> CGRect? {
        if !hidden(CGPoint(x: part.midX, y: part.midY)) { return part }
        let (w, h) = (part.width / 2, part.height / 2)
        for (dx, dy) in [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0)] {
            let quarter = CGRect(x: part.minX + dx * w, y: part.minY + dy * h, width: w, height: h)
            if !hidden(CGPoint(x: quarter.midX, y: quarter.midY)) { return quarter }
        }
        return nil
    }

    private static func near(_ a: CGRect, _ b: CGRect) -> Bool {
        abs(a.minX - b.minX) + abs(a.minY - b.minY) + abs(a.width - b.width) + abs(a.height - b.height) <= 6
    }
}

public enum ElementCheck {
    /// Frames may differ by this much (points) from rounding alone.
    public static let tolerance = 1.0

    /// nil when `now` is still the element the table listed; otherwise why
    /// not (the client reports any of these as `stale_target`).
    public static func changed(_ then: ElementSnapshot, _ now: ElementSnapshot?) -> String? {
        guard let now else { return "element gone" }
        if now.pid != then.pid { return "element in another process" }
        if now.role != then.role { return "role changed" }
        if now.name != then.name { return "label changed" }
        guard now.frame.count == 4, then.frame.count == 4 else { return "frame unknown" }
        for i in 0..<4 where abs(now.frame[i] - then.frame[i]) > tolerance { return "frame changed" }
        return nil
    }

    /// Where a click on the element lands: the middle of the part the table saw, moved as far as the element moved
    /// (a fresh read knows no scroll area, so its own middle is the whole element's).
    public static func aim(_ then: ElementSnapshot, _ now: ElementSnapshot) -> (x: Double, y: Double)? {
        guard let c = then.center, then.frame.count == 4, now.frame.count == 4 else { return now.center }
        return (c.x + now.frame[0] - then.frame[0], c.y + now.frame[1] - then.frame[1])
    }
}

/// One listed element: what goes on the wire, plus the client's handle and
/// snapshot for the re-check.
public struct ElementEntry<Ref> {
    public var info: AXElementInfo
    public var actionable: Bool
    public var snapshot: ElementSnapshot
    public var ref: Ref
    /// In the main part of its window (`ElementVisibility.mainPart`), not in a toolbar or a sidebar.
    public var inMain: Bool

    public init(info: AXElementInfo, actionable: Bool, snapshot: ElementSnapshot, ref: Ref, inMain: Bool = true) {
        self.info = info
        self.actionable = actionable
        self.snapshot = snapshot
        self.ref = ref
        self.inMain = inMain
    }
}

public enum ElementOrdering {
    public static let defaultLimit = 150

    /// Visible and actionable first (enabled controls, then disabled ones,
    /// then text and images), each group in reading order; capped at `limit`
    /// and numbered from 1. When there are too many, what is kept goes controls
    /// before text, and the main part of the window before toolbars and sidebars,
    /// so they never push the content out; the kept ones are numbered in the
    /// order above. Returns the entries and whether any were cut.
    public static func numbered<Ref>(_ items: [ElementEntry<Ref>], limit: Int = defaultLimit) -> ([ElementEntry<Ref>], Bool) {
        func group(_ e: ElementEntry<Ref>) -> Int { e.actionable ? (e.snapshot.enabled ? 0 : 1) : 2 }
        let sorted = items.enumerated().sorted { a, b in
            let ka = (group(a.element), a.element.info.y / 8, a.element.info.x, a.offset)
            let kb = (group(b.element), b.element.info.y / 8, b.element.info.x, b.offset)
            return ka < kb
        }
        var chosen = sorted
        if sorted.count > limit {
            func rank(_ e: ElementEntry<Ref>) -> Int { e.info.role == "AXTab" ? 0 : (e.actionable ? 0 : 2) + (e.inMain ? 0 : 1) }  // the tab strip is toolbar, and "go to the X tab" needs it
            let byRank = sorted.indices.sorted { (rank(sorted[$0].element), $0) < (rank(sorted[$1].element), $1) }
            let keep = Set(byRank.prefix(max(0, limit)).map { sorted[$0].offset })
            chosen = sorted.filter { keep.contains($0.offset) }
        }
        var out = chosen.map(\.element)
        for i in out.indices {
            out[i].info.n = i + 1
            out[i].info.enabled = out[i].snapshot.enabled ? nil : false
        }
        return (out, items.count > out.count)
    }

    /// The first entry whose handle has the cursor gets `focused: true`. The caller reads which handle
    /// that is once per table, so no element is asked.
    public static func marking<Ref>(_ items: [ElementEntry<Ref>], focused isFocused: (Ref) -> Bool) -> [ElementEntry<Ref>] {
        guard let i = items.firstIndex(where: { isFocused($0.ref) }) else { return items }
        var out = items
        out[i].info.focused = true
        return out
    }

    /// Same elements, same names, same rects: the brain's table still holds.
    public static func sameTable<Ref>(_ a: [ElementEntry<Ref>], _ b: [ElementEntry<Ref>]) -> Bool {
        a.count == b.count && zip(a, b).allSatisfy { $0.info == $1.info }
    }
}

/// The client's last few tables, so a command written against a table the
/// brain showed a moment ago still resolves (and is then re-checked).
public struct ElementTableStore<Ref> {
    public var capacity: Int
    public private(set) var order: [String] = []
    var tables: [String: [Int: ElementEntry<Ref>]] = [:]
    var counter = 0

    public init(capacity: Int = 32) { self.capacity = capacity }

    /// Store a numbered table; returns its id.
    public mutating func add(_ entries: [ElementEntry<Ref>]) -> String {
        counter += 1
        let id = "e\(counter)"
        var byN: [Int: ElementEntry<Ref>] = [:]
        for e in entries { if let n = e.info.n { byN[n] = e } }
        tables[id] = byN
        order.append(id)
        while order.count > capacity { tables[order.removeFirst()] = nil }
        return id
    }

    public var latest: String? { order.last }

    public func lookup(table: String, n: Int) -> ElementEntry<Ref>? { tables[table]?[n] }

    public mutating func removeAll() {
        tables.removeAll()
        order.removeAll()
    }
}
