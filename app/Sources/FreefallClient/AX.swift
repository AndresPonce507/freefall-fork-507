import AppKit
import ApplicationServices
import FreefallCore

/// Thin, fail-soft wrapper over the Accessibility API. Every call returns nil
/// or false instead of throwing, so the executor can fall back to events.
public struct AXNode: CustomStringConvertible {
    /// How long one AX call may wait on a hung app. Every element made here gets it, because the system default is 6 s.
    public static let messagingTimeout: Float = 0.1
    /// Actions such as a press can block until the app handles them; cut short they would be redone as a click.
    static let actionTimeout: Float = 1
    public let element: AXUIElement

    public init(_ element: AXUIElement) {
        self.init(element, setTimeout: { AXUIElementSetMessagingTimeout($0, $1) })
    }

    init(_ element: AXUIElement, setTimeout: (AXUIElement, Float) -> Void) {
        self.element = element
        setTimeout(element, Self.messagingTimeout)
    }

    public static func application(pid: pid_t) -> AXNode { AXNode(AXUIElementCreateApplication(pid)) }
    public static var systemWide: AXNode { AXNode(AXUIElementCreateSystemWide()) }

    public func attr(_ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        let err = AXUIElementCopyAttributeValue(element, name as CFString, &value)
        return err == .success ? value : nil
    }

    public func string(_ name: String) -> String? {
        guard let v = attr(name) else { return nil }
        if let s = v as? String { return s }
        if let n = v as? NSNumber { return n.stringValue }
        return nil
    }

    public var role: String { string(kAXRoleAttribute) ?? "" }
    public var subrole: String { string(kAXSubroleAttribute) ?? "" }
    public var title: String { string(kAXTitleAttribute) ?? "" }
    public var identifier: String { string(kAXIdentifierAttribute) ?? "" }
    public var label: String { string(kAXDescriptionAttribute) ?? "" }
    public var value: String? { string(kAXValueAttribute) }
    public var enabled: Bool { (attr(kAXEnabledAttribute) as? Bool) ?? true }
    public var pid: pid_t {
        var p: pid_t = 0
        AXUIElementGetPid(element, &p)
        return p
    }

    public var children: [AXNode] {
        guard let arr = attr(kAXChildrenAttribute) as? [AXUIElement] else { return [] }
        return arr.map(AXNode.init)
    }

    public var parent: AXNode? {
        guard let v = attr(kAXParentAttribute), CFGetTypeID(v) == AXUIElementGetTypeID() else { return nil }
        return AXNode(v as! AXUIElement)
    }

    public var focused: AXNode? {
        guard let v = attr(kAXFocusedUIElementAttribute), CFGetTypeID(v) == AXUIElementGetTypeID() else { return nil }
        return AXNode(v as! AXUIElement)
    }

    public var windows: [AXNode] {
        guard let arr = attr(kAXWindowsAttribute) as? [AXUIElement] else { return [] }
        return arr.map(AXNode.init)
    }

    func node(_ name: String) -> AXNode? {
        guard let v = attr(name), CFGetTypeID(v) == AXUIElementGetTypeID() else { return nil }
        return AXNode(v as! AXUIElement)
    }

    /// Every window we can reach. `AXWindows` can come back empty (for example
    /// while the app's windows sit on another Space, or a browser's page tree is asleep), so also try the main and
    /// focused window, the focused element's window, and window children; `AXRoots` keeps only real ones.
    public var allWindows: [AXNode] { windowsReached().kept }

    /// `kept` are the roots a walk starts from; `found` is how many windows there were before `AXRoots` dropped the application itself.
    func windowsReached() -> (kept: [AXNode], found: Int) {
        let focus = focused
        var out = windows
        let extra = [node(kAXMainWindowAttribute), node(kAXFocusedWindowAttribute), focus?.node(kAXWindowAttribute),
                     focus.flatMap { $0.role == "AXWindow" ? $0 : nil }]
        for case let w? in extra where !out.contains(where: { CFEqual($0.element, w.element) }) { out.append(w) }
        for c in children where c.role == "AXWindow" && !out.contains(where: { CFEqual($0.element, c.element) }) { out.append(c) }
        return (AXRoots.pick(out, focused: focus, role: { $0.role }, parent: { $0.parent }), out.count)
    }

    /// Frame in Quartz global points (top-left origin).
    public var frame: CGRect? {
        guard let p = attr(kAXPositionAttribute), let s = attr(kAXSizeAttribute) else { return nil }
        var point = CGPoint.zero
        var size = CGSize.zero
        guard CFGetTypeID(p) == AXValueGetTypeID(), CFGetTypeID(s) == AXValueGetTypeID() else { return nil }
        AXValueGetValue(p as! AXValue, .cgPoint, &point)
        AXValueGetValue(s as! AXValue, .cgSize, &size)
        return CGRect(origin: point, size: size)
    }

    public var actions: [String] {
        var names: CFArray?
        guard AXUIElementCopyActionNames(element, &names) == .success, let arr = names as? [String] else { return [] }
        return arr
    }

    public func isSettable(_ name: String) -> Bool {
        var settable = DarwinBoolean(false)
        return AXUIElementIsAttributeSettable(element, name as CFString, &settable) == .success && settable.boolValue
    }

    /// The longer wait lasts for the call only: the reads after it must not wait a second each on a hung app.
    public func perform(_ action: String, setTimeout: (AXUIElement, Float) -> Void = { AXUIElementSetMessagingTimeout($0, $1) }) -> AXError {
        setTimeout(element, Self.actionTimeout)
        defer { setTimeout(element, Self.messagingTimeout) }
        return AXUIElementPerformAction(element, action as CFString)
    }

    /// A write is queued in the app even when its reply is late, so the wait matches an action's.
    @discardableResult
    public func set(_ name: String, _ value: CFTypeRef, setTimeout: (AXUIElement, Float) -> Void = { AXUIElementSetMessagingTimeout($0, $1) }) -> Bool {
        setTimeout(element, Self.actionTimeout)
        defer { setTimeout(element, Self.messagingTimeout) }
        return AXUIElementSetAttributeValue(element, name as CFString, value) == .success
    }

    /// Hit test. On an application element the app itself answers, so this
    /// works even when other windows cover the point.
    public func element(at point: CGPoint) -> AXNode? {
        var out: AXUIElement?
        guard AXUIElementCopyElementAtPosition(element, Float(point.x), Float(point.y), &out) == .success, let e = out else {
            return nil
        }
        return AXNode(e)
    }

    /// Hit test with a fallback: when the app does not answer the hit test
    /// (seen right after launch), walk its windows for the smallest element
    /// whose frame holds the point.
    public func elementOrDeepest(at p: CGPoint) -> AXNode? {
        // Inactive apps can answer with an element that does not hold the point
        // (often their menu bar); ignore such hits.
        let hit = element(at: p).flatMap { h -> AXNode? in
            guard h.role != "AXApplication" else { return h }
            return (h.frame?.contains(p) ?? false) ? h : nil
        }
        // A hit on a leaf is final; a hit on a container (window, group) is
        // refined by walking down, because some apps answer coarse hit tests
        // when their window is not on the current Space.
        let containers: Set<String> = ["AXApplication", "AXWindow", "AXGroup", "AXScrollArea", "AXSplitGroup", "AXLayoutArea"]
        if let h = hit, !containers.contains(h.role) { return h }
        let roots = hit.map { $0.role == "AXApplication" ? allWindows : [$0] } ?? allWindows
        return HitWalk.smallest(roots: roots, at: p, now: { ProcessInfo.processInfo.systemUptime },
                                frame: { $0.frame }, children: { $0.children })
    }

    /// Depth-first search, bounded so a huge tree cannot stall the executor.
    public func first(maxNodes: Int = 4000, where match: (AXNode) -> Bool) -> AXNode? {
        var stack = [self]
        var seen = 0
        while let n = stack.popLast(), seen < maxNodes {
            seen += 1
            if match(n) { return n }
            stack.append(contentsOf: n.children.reversed())
        }
        return nil
    }

    public static let textRoles: Set<String> = ["AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"]
    public static let pressRoles: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXMenuItem", "AXMenuButton", "AXPopUpButton",
        "AXLink", "AXDisclosureTriangle", "AXMenuBarItem", "AXTab",
    ]

    public var isText: Bool { Self.textRoles.contains(role) }
    public var isPressable: Bool { Self.pressRoles.contains(role) || actions.contains(kAXPressAction) && role != "AXWindow" }

    /// A password field (NSSecureTextField reports role AXTextField with
    /// subrole AXSecureTextField). Its value is never read back or reported.
    public var isSecure: Bool { AXSearch.isSecure(role: role, subrole: subrole) }

    /// One batch read, so a hung app costs one short wait and not ten.
    public var summary: [String: String] {
        let r = AXReading<AXNode>(values: AXBatch.read(element) ?? [], node: { _ in nil })
        var d = ["role": r.role]
        if !r.title.isEmpty { d["title"] = r.title }
        if !r.identifier.isEmpty { d["id"] = r.identifier }
        if !r.label.isEmpty { d["label"] = r.label }
        if !AXSearch.isSecure(role: r.role, subrole: r.subrole), !r.value.isEmpty { d["value"] = String(r.value.prefix(200)) }
        return d
    }

    public var description: String {
        let name = [title, label, identifier].first(where: { !$0.isEmpty }) ?? ""
        return "\(role)\(name.isEmpty ? "" : " '\(name)'")\(value.map { " value='\($0.prefix(60))'" } ?? "")"
    }
}

public enum AXPermission {
    public static var trusted: Bool { AXIsProcessTrusted() }

    /// Shows the system prompt only when `prompt` is true.
    public static func check(prompt: Bool) -> Bool {
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        return AXIsProcessTrustedWithOptions([key: prompt] as CFDictionary)
    }
}

/// Finding running apps by name or bundle id; else by the same everyday-name rule as `open` (OpenTarget.pick).
public enum Apps {
    public static func find(_ nameOrBundle: String) -> NSRunningApplication? {
        let q = nameOrBundle.lowercased()
        let apps = NSWorkspace.shared.runningApplications
        return apps.first { $0.bundleIdentifier?.lowercased() == q }
            ?? apps.first { $0.localizedName?.lowercased() == q }
            ?? apps.first { $0.executableURL?.lastPathComponent.lowercased() == q }
            ?? OpenTarget.pick(q, among: apps.compactMap(\.localizedName)).flatMap { n in apps.first { $0.localizedName == n } }
    }

    public static var frontmost: NSRunningApplication? { NSWorkspace.shared.frontmostApplication }

    /// True for the mouse pointer's own window and anything drawn at or above its level: always over everything, never a window that
    /// covers a point. Every place that asks what is on top leaves these rows out (the menu bar, the Dock, banners and menus are lower).
    public static func isPointerLevel(_ w: [String: Any]) -> Bool {
        ((w[kCGWindowLayer as String] as? NSNumber)?.intValue ?? 0) >= Int(CGWindowLevelForKey(.cursorWindow))
    }

    /// The window on top at a point, from CGWindowListCopyWindowInfo rows (front to back, every layer).
    /// A window of another layer than 0 is hit only when its owner also owns a normal window
    /// (or it is an open menu) and it sits below the Dock; anything else on top, like the Dock or the menu bar, blocks the point.
    /// Freefall's own windows (`excluding`) and fully transparent ones are looked through.
    public static func ownerAt(_ p: CGPoint, in info: [[String: Any]], excluding: Set<pid_t> = []) -> PointOwner {
        let covering = info.filter { w in
            guard let pid = w[kCGWindowOwnerPID as String] as? pid_t, !excluding.contains(pid),
                let b = w[kCGWindowBounds as String] as? [String: CGFloat]
            else { return false }
            if let a = (w[kCGWindowAlpha as String] as? NSNumber)?.doubleValue, a <= 0 { return false }
            if isPointerLevel(w) { return false }
            return CGRect(x: b["X"] ?? 0, y: b["Y"] ?? 0, width: b["Width"] ?? 0, height: b["Height"] ?? 0).contains(p)
        }
        func pid(_ w: [String: Any]) -> pid_t? { w[kCGWindowOwnerPID as String] as? pid_t }
        func layer(_ w: [String: Any]) -> Int { w[kCGWindowLayer as String] as? Int ?? 0 }
        guard let top = covering.first, let topPID = pid(top) else { return .none }
        let menu = Int(CGWindowLevelForKey(.popUpMenuWindow))
        let dock = Int(CGWindowLevelForKey(.dockWindow))
        let hasNormalWindow = info.contains { layer($0) == 0 && pid($0) == topPID }  // anywhere: a panel beside its window is its own
        if layer(top) == 0 || layer(top) == menu || (layer(top) < dock && hasNormalWindow) { return .app(topPID) }
        return .blocked(top[kCGWindowOwnerName as String] as? String)
    }

    /// The app that owns the on-screen window under a global point; nil when there is none or a system layer covers it.
    public static func pidAt(_ p: CGPoint, excluding: Set<pid_t> = []) -> pid_t? {
        guard let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]],
            case .app(let pid) = ownerAt(p, in: info, excluding: excluding)
        else { return nil }
        return pid
    }
}

/// Who gets a click at a point. `blocked` carries the covering window's owner name, for the local log only.
public enum PointOwner: Equatable {
    case app(pid_t)
    case blocked(String?)
    case none
}

/// Where a walk of an app starts.
enum AXRoots {
    /// Never the application itself (a browser can answer its focused window with it, and a walk from it meets only the menu bar).
    /// With no real window left, the window, else the web area, the focused element sits in.
    static func pick<N>(_ listed: [N], focused: N?, role: (N) -> String, parent: (N) -> N?) -> [N] {
        let real = listed.filter { role($0) != "AXApplication" }
        guard real.isEmpty, var up = focused else { return real }
        var webArea: N?
        for _ in 0..<40 {
            if role(up) == "AXWindow" { return [up] }
            if webArea == nil, role(up) == "AXWebArea" { webArea = up }
            guard let next = parent(up) else { break }
            up = next
        }
        return webArea.map { [$0] } ?? []
    }
}

/// The bounded walk behind `elementOrDeepest`. Generic, so tests walk a fake tree with an injected clock.
enum HitWalk {
    static let budget: TimeInterval = 0.05
    static let maxNodes = 3000

    static func smallest<N>(roots: [N], at p: CGPoint, now: () -> TimeInterval,
                            frame: (N) -> CGRect?, children: (N) -> [N]) -> N? {
        let end = now() + budget
        var best: (node: N, area: CGFloat)?
        var stack = roots
        var seen = 0
        while seen < maxNodes, now() < end, let n = stack.popLast() {
            seen += 1
            guard let f = frame(n), f.contains(p) else { continue }
            let area = f.width * f.height
            if best.map({ area <= $0.area }) ?? true { best = (n, area) }
            stack.append(contentsOf: children(n))
        }
        return best?.node
    }
}
