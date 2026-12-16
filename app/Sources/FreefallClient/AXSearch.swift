import AppKit
import FreefallCore

/// Answers `ax.query`: the actionable elements of the target app (or, only
/// in a session without a target, the frontmost app) with their frames in
/// screenshot pixels. The brain matches spoken targets ("the search field",
/// "the second result") against these before it pays for a grounding model.
public enum AXSearch {
    static let roles: Set<String> = AXNode.textRoles.union(AXNode.pressRoles).union([
        "AXStaticText", "AXCell", "AXRow", "AXImage", "AXLink", "AXDisclosureTriangle",
    ])

    /// Seconds one walk may take, and how long one AX call may wait on a hung app.
    static let timeBudget = 0.15
    /// Characters of an element's value that are sent (the brain's own limit is the same).
    static let valueLimit = 400

    nonisolated(unsafe) private static var lastNote: (pid: pid_t, at: Double)?

    /// The app AX may read. With a target set, only that target: the process
    /// instance the capture is bound to (pid plus start time) when there is
    /// one, else the target by name, bundle id or pid; nil when it is not
    /// running. Never another app then, not even the frontmost one. Only a
    /// session without a target falls back to the frontmost app.
    public static func app(target: String?, bound: ProcessIdentity? = nil) -> NSRunningApplication? {
        if let t = target {
            if let b = bound {
                guard ProcessIdentity.stillBound(b, current: ProcessIdentity.of(b.pid)) else { return nil }
                return NSRunningApplication(processIdentifier: b.pid)
            }
            return ScreenCapturer.targetProcess(t)
        }
        let own = ProcessInfo.processInfo.processIdentifier
        if let f = Apps.frontmost, f.processIdentifier != own { return f }
        return nil
    }

    /// Password fields (NSSecureTextField reports role AXTextField with
    /// subrole AXSecureTextField) are never listed, so their values never leave.
    public static func isSecure(role: String, subrole: String) -> Bool {
        role == "AXSecureTextField" || subrole == "AXSecureTextField"
    }

    public static func elements(of a: NSRunningApplication?, mapping: Mapping?, limit: Int = 300, maxNodes: Int = 4000) -> (String?, [AXElementInfo]) {
        let (name, found, _, _, _) = collect(of: a, mapping: mapping, limit: limit, maxNodes: maxNodes)
        return (name, found.map(\.info))
    }

    /// The walk behind `elements` and the element table (`ElementReader`):
    /// each listed element with its AX handle and snapshot. `truncated` when
    /// the time limit, `limit` or `maxNodes` cut the walk short. `focused` is the element that has the cursor,
    /// asked of the app once (a password field is never listed, so never marked).
    static func collect(of a: NSRunningApplication?, mapping: Mapping?, limit: Int, maxNodes: Int, enoughMain: Int = .max,
                        log: (String) -> Void = { NSLog("Freefall: %@", $0) })
        -> (String?, [(node: AXNode, info: AXElementInfo, snapshot: ElementSnapshot, inMain: Bool)], truncated: Bool, focused: AXUIElement?, nothing: NothingListed?)
    {
        guard let a, let m = mapping else { return (nil, [], false, nil, nil) }
        let started = ProcessInfo.processInfo.systemUptime
        WebAXSwitch.shared.activate(a)
        let root = AXNode.application(pid: a.processIdentifier)
        let focused = root.focused?.element
        let d = m.display
        let screen = CGRect(x: d.x, y: d.y, width: d.widthPt, height: d.heightPt)
        let (windows, windowsFound) = root.windowsReached()
        let limits = AXWalkLimits(limit: limit, maxNodes: maxNodes, seconds: timeBudget,
                                  screen: screen, stack: windowStack(screen: screen), pid: a.processIdentifier,
                                  windows: windows.compactMap { AXBatch.read($0.element).flatMap { AXReading(values: $0, node: AXBatch.node).frame } },
                                  enoughMain: enoughMain)
        let (found, truncated) = AXWalk.run(
            roots: windows, limits: limits, now: { ProcessInfo.processInfo.systemUptime },
            read: { n in AXBatch.read(n.element).map { AXReading(values: $0, node: AXBatch.node) } },
            list: { r, n -> (node: AXNode, info: AXElementInfo, snapshot: ElementSnapshot, inMain: Bool)? in
                guard let info = info(from: r, mapping: m), let snap = ElementReader.snapshot(r, pid: a.processIdentifier) else { return nil }
                return (n, info, snap, r.inMain)
            })
        var nothing: NothingListed?
        if WebAccessibility.listsNothing(found.map(\.info.role)) {
            WebAXSwitch.shared.nudge(a)
            let now = ProcessInfo.processInfo.systemUptime
            let t = limits.tally
            nothing = NothingListed(windows: windowsFound, roots: windows.count, read: t.read, offDisplay: t.offDisplay, covered: t.covered,
                                    unnamed: t.unnamed, seconds: now - started)
            if lastNote.map({ $0.pid != a.processIdentifier || now - $0.at > 10 }) ?? true {  // one line per app, not one per retry
                lastNote = (a.processIdentifier, now)
                log(nothingListedNote(app: a.bundleIdentifier, front: a.isActive, windowsFound: windowsFound, roots: windows.count,
                                      tally: limits.tally, took: now - started))
            }
        }
        return (a.localizedName, found, truncated, focused, nothing)
    }

    /// The one line for an app that listed nothing: counts only, no titles or page text, so the next one tells the causes apart.
    static func nothingListedNote(app: String?, front: Bool, windowsFound: Int, roots: Int, tally t: AXWalkTally, took: Double) -> String {
        "nothing listed: app=\(app ?? "?") front=\(front) axWindows=\(windowsFound) roots=\(roots) read=\(t.read) "
            + "offDisplay=\(t.offDisplay) covered=\(t.covered) unnamed=\(t.unnamed) took=\(String(format: "%.2f", took))s"
    }

    /// The Dock and Notification Center keep a display-sized window at layer 20 and up that catches the pointer and shows nothing.
    private static let overlayOwners: Set<String> = ["com.apple.dock", "com.apple.notificationcenterui"]
    static let overlayLayer = 20

    static func ownsOverlay(_ pid: pid_t) -> Bool {
        NSRunningApplication(processIdentifier: pid)?.bundleIdentifier.map(overlayOwners.contains) ?? false
    }

    /// The windows on the screen, front to back, read once per list (Freefall's own are left out, and so is a system overlay
    /// as big as the display: it covers nothing he can see; a menu bar strip, a banner or the Dock itself is smaller and stays).
    static func windowStack(screen: CGRect, rows: [[String: Any]]? = nil, isOverlayOwner: (pid_t) -> Bool = ownsOverlay) -> [StackWindow] {
        let own = ProcessInfo.processInfo.processIdentifier
        let all = rows ?? CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return all.compactMap { w in
            guard let b = w[kCGWindowBounds as String] as? [String: CGFloat], let pid = (w[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value,
                  pid != own, ((w[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 1) > 0, !Apps.isPointerLevel(w) else { return nil }
            let rect = CGRect(x: b["X"] ?? 0, y: b["Y"] ?? 0, width: b["Width"] ?? 0, height: b["Height"] ?? 0)
            let layer = (w[kCGWindowLayer as String] as? NSNumber)?.intValue ?? 0
            if layer >= overlayLayer, rect.insetBy(dx: -3, dy: -3).contains(screen), isOverlayOwner(pid) { return nil }
            return StackWindow(rect: rect, pid: pid)
        }
    }

    /// The element a reading describes, in screenshot pixels, the part of it he sees; nil when it is
    /// not an actionable role, has no usable frame on the display, or no name.
    static func info<N>(from r: AXReading<N>, mapping m: Mapping) -> AXElementInfo? {
        guard roles.contains(r.role), let f = r.visible ?? r.frame, f.width > 1, f.height > 1,
              r.isNamed, let p0 = m.toShot(f.minX, f.minY),
              let p1 = m.toShot(min(f.maxX, m.display.x + m.display.widthPt - 0.5), min(f.maxY, m.display.y + m.display.heightPt - 0.5))
        else { return nil }
        return AXElementInfo(role: r.role, title: r.title.nilIfEmpty, label: r.label.nilIfEmpty, placeholder: r.placeholder.nilIfEmpty,
                             id: r.identifier.nilIfEmpty, value: String(r.value.prefix(AXSearch.valueLimit)).nilIfEmpty,
                             x: p0.x, y: p0.y, w: max(1, p1.x - p0.x), h: max(1, p1.y - p0.y))
    }

    /// The app's on-screen window rectangles in frame pixels (the same
    /// rectangles the capture mask keeps), so the brain can check that a
    /// frame shows nothing outside them.
    public static func windowRects(of a: NSRunningApplication?, mapping: Mapping?) -> [[Int]] {
        guard let a, let m = mapping else { return [] }
        return CaptureSource.maskRects(windows: ScreenCapturer.windowBounds(pid: a.processIdentifier), mapping: m)
    }
}

/// The attributes read for each node, in one `AXUIElementCopyMultipleAttributeValues` call.
enum AXSlot: String, CaseIterable {
    case role = "AXRole", subrole = "AXSubrole", title = "AXTitle", label = "AXDescription", identifier = "AXIdentifier"
    case value = "AXValue", placeholder = "AXPlaceholderValue", position = "AXPosition", size = "AXSize"
    case enabled = "AXEnabled", children = "AXChildren", visibleRows = "AXVisibleRows", visibleChildren = "AXVisibleChildren"
}

enum AXBatch {
    static func read(_ e: AXUIElement) -> [Any?]? {
        AXUIElementSetMessagingTimeout(e, AXNode.messagingTimeout)  // a timeout holds only for the element it is set on
        var out: CFArray?
        let names = AXSlot.allCases.map(\.rawValue) as CFArray
        guard AXUIElementCopyMultipleAttributeValues(e, names, [], &out) == .success, let arr = out as? [AnyObject] else { return nil }
        return arr
    }

    static func node(_ v: Any) -> AXNode? {
        CFGetTypeID(v as AnyObject) == AXUIElementGetTypeID() ? AXNode(v as! AXUIElement) : nil
    }
}

/// One node's attributes, parsed from a batch answer. Attributes the node
/// could not answer (the batch holds an AX error value for them) stay empty.
struct AXReading<Node> {
    var role = "", subrole = "", title = "", label = "", identifier = "", placeholder = "", value = ""
    var frame: CGRect?
    /// The part of `frame` that is on the display and inside its scroll areas and window; set by the walk, nil when all of it shows.
    var visible: CGRect?
    /// Not in a toolbar or a sidebar of its window; set by the walk.
    var inMain = true
    var enabled = true
    var children: [Node] = []

    init(values: [Any?], node: (Any) -> Node?) {
        var by: [AXSlot: Any] = [:]
        for (slot, v) in zip(AXSlot.allCases, values) {
            if let v, !Self.isError(v) { by[slot] = v }
        }
        func text(_ s: AXSlot) -> String { (by[s] as? String) ?? (by[s] as? NSNumber)?.stringValue ?? "" }
        subrole = text(.subrole)
        role = subrole == "AXTabButton" ? "AXTab" : text(.role)  // a tab is a radio button to AX; the brain calls it a tab
        title = text(.title)
        label = text(.label)
        identifier = text(.identifier)
        placeholder = text(.placeholder)
        value = text(.value)
        enabled = (by[.enabled] as? Bool) ?? true
        // A long list answers with the rows on screen when the app can say; else every child is read, as before.
        let sets = Self.listRoles.contains(role) ? [by[.visibleRows], by[.visibleChildren]] : []
        let shown = sets.compactMap { ($0 as? [Any])?.compactMap(node) }.first { !$0.isEmpty }
        children = shown ?? (by[.children] as? [Any])?.compactMap(node) ?? []
        var p = CGPoint.zero, sz = CGSize.zero
        if Self.decode(by[.position], .cgPoint, &p), Self.decode(by[.size], .cgSize, &sz) { frame = CGRect(origin: p, size: sz) }
    }

    private static var listRoles: Set<String> { ["AXTable", "AXOutline", "AXList"] }

    var isNamed: Bool { [title, label, identifier, placeholder, value].contains { !$0.isEmpty } }

    private static func isError(_ v: Any) -> Bool {
        CFGetTypeID(v as AnyObject) == AXValueGetTypeID() && AXValueGetType(v as! AXValue) == .axError
    }

    private static func decode(_ v: Any?, _ type: AXValueType, _ out: UnsafeMutableRawPointer) -> Bool {
        guard let v, CFGetTypeID(v as AnyObject) == AXValueGetTypeID() else { return false }
        return AXValueGetValue(v as! AXValue, type, out)
    }
}

struct AXWalkLimits {
    var limit: Int
    var maxNodes: Int
    var seconds: Double
    var screen: CGRect
    /// The windows on the screen, front to back, and the app's pid: what covers an element.
    var stack: [StackWindow] = []
    var pid: Int32 = 0
    /// The frames of the app's own AX windows: only these of its windows can cover an element.
    var windows: [CGRect] = []
    /// Stop once this many listed elements are in the main part of their window.
    var enoughMain = Int.max
    var tally = AXWalkTally()
}

/// What a walk dropped and why, for the log line when nothing is listed.
final class AXWalkTally {
    var read = 0, offDisplay = 0, covered = 0, unnamed = 0
}

/// A node waiting in the walk, with what cuts it: the scroll areas and window above it, and the window (or popover) it sits in.
struct AXWalkPlace<Node> {
    var node: Node
    var clip: CGRect
    var surface: CGRect
}

enum AXWalk {
    /// Roles whose frame is a place of its own: content is cut to it, and a popover or menu may hang outside its window.
    static let surfaces: Set<String> = ["AXWindow", "AXPopover", "AXMenu", "AXSheet", "AXDrawer"]

    /// Depth-first over `roots`, listing what `list` accepts. Password fields
    /// are dropped with everything under them. A node is cut to its scroll
    /// areas, its window and the display (`visible`); nothing left drops it
    /// with its children. A listed element whose five spots another window covers
    /// is dropped; one covered in the middle only keeps the part beside it. Text fields are not
    /// descended into. Stops when the time, node or list limit is hit, or enough
    /// of the main part is listed, and says so in `truncated`.
    static func run<N, T>(roots: [N], limits: AXWalkLimits, now: () -> Double, read: (N) -> AXReading<N>?,
                          list: (AXReading<N>, N) -> T?) -> (items: [T], truncated: Bool)
    {
        let deadline = now() + limits.seconds
        var out: [T] = []
        var stack = roots.map { AXWalkPlace(node: $0, clip: limits.screen, surface: limits.screen) }
        var seen = 0, inMain = 0
        while let p = stack.popLast() {
            if seen >= limits.maxNodes || out.count >= limits.limit || inMain >= limits.enoughMain || now() >= deadline { return (out, true) }
            seen += 1
            guard var r = read(p.node) else { continue }
            limits.tally.read += 1
            guard !AXSearch.isSecure(role: r.role, subrole: r.subrole) else { continue }
            guard let cut = cutTo(&r, p, limits) else { limits.tally.offDisplay += 1; continue }
            if AXSearch.roles.contains(r.role), !r.isNamed { limits.tally.unnamed += 1 }
            if !covered(&r, surface: cut.surface, limits), let item = list(r, p.node) {
                out.append(item)
                if r.inMain { inMain += 1 }
            }
            if !AXNode.textRoles.contains(r.role) { stack.append(contentsOf: r.children.reversed().map { AXWalkPlace(node: $0, clip: cut.clip, surface: cut.surface) }) }
        }
        return (out, false)
    }

    /// The clip and surface the node's children get, with its visible part and `inMain` set on `r`; nil when none of it shows.
    private static func cutTo<N>(_ r: inout AXReading<N>, _ p: AXWalkPlace<N>, _ limits: AXWalkLimits) -> (clip: CGRect, surface: CGRect)? {
        guard let f = r.frame, !f.isEmpty else { return (p.clip, p.surface) }
        var (clip, surface) = (p.clip, p.surface)
        if surfaces.contains(r.role) { (clip, surface) = (limits.screen, f) }
        guard let part = ElementVisibility.part(of: f, in: clip) else { return nil }
        if part != f { r.visible = part }
        r.inMain = ElementVisibility.mainPart(of: surface).contains(CGPoint(x: part.midX, y: part.midY))
        if surfaces.contains(r.role) || r.role == "AXScrollArea" { clip = part }
        return (clip, surface)
    }

    /// True when other windows cover a listable element wholly; one covered only in its middle gets the part beside it as `visible`.
    private static func covered<N>(_ r: inout AXReading<N>, surface: CGRect, _ limits: AXWalkLimits) -> Bool {
        guard !limits.stack.isEmpty, AXSearch.roles.contains(r.role), r.isNamed, let f = r.visible ?? r.frame else { return false }
        let hides = { (p: CGPoint) in ElementVisibility.hides(limits.stack, point: p, surface: surface, pid: limits.pid, windows: limits.windows) }
        guard let part = ElementVisibility.uncovered(f, hidden: hides) else { limits.tally.covered += 1; return true }
        if part != f { r.visible = part }
        return false
    }
}

extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}
