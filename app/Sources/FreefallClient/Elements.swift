import AppKit
import FreefallCore

/// Reads the target app's element table (`ax.elements`) with the same walk
/// `ax.query` uses (`AXSearch`), and re-reads one element before acting.
///
/// Privacy: only the app the capture is bound to (pid plus start time) is
/// read, never another app; password fields and what is under them are never
/// listed. Each element is cut to its scroll area, window and display; one
/// whose middle another window covers is not listed.
public enum ElementReader {
    /// Roles the model acts on directly (listed first).
    static let actionable: Set<String> = AXNode.textRoles.union(AXNode.pressRoles).union(["AXCell", "AXRow"])

    public static func snapshot(_ n: AXNode) -> ElementSnapshot? {
        guard let values = AXBatch.read(n.element) else { return nil }
        return snapshot(AXReading(values: values, node: AXBatch.node), pid: n.pid)
    }

    static func snapshot<N>(_ r: AXReading<N>, pid: pid_t) -> ElementSnapshot? {
        guard !r.role.isEmpty, let f = r.frame else { return nil }  // gone, or not on screen
        let name = [r.title, r.label, r.placeholder, r.identifier].joined(separator: "\u{1F}")
        func box(_ f: CGRect) -> [Double] { [Double(f.minX), Double(f.minY), Double(f.width), Double(f.height)] }
        return ElementSnapshot(role: r.role, name: name, frame: box(f), enabled: r.enabled, pid: pid, visible: r.visible.map(box))
    }

    /// Elements of the main part of the window after which the walk stops: three lists' worth, so what is cut is toolbar and sidebar.
    static let enoughMain = 3 * ElementOrdering.defaultLimit

    /// A title on one line: line breaks and other control characters become spaces, so it cannot start a fake line in a prompt.
    static func oneLine(_ s: String) -> String {
        s.components(separatedBy: CharacterSet.controlCharacters.union(.newlines)).filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// The title of the app's front window, for the list; two questions to the app.
    public static func windowTitle(of app: NSRunningApplication?) -> String? {
        guard let app else { return nil }
        let root = AXNode.application(pid: app.processIdentifier)
        return (root.node(kAXFocusedWindowAttribute) ?? root.node(kAXMainWindowAttribute))?.title
    }

    /// The numbered table for one frame: actionable and enabled first, at most `limit`. The whole walk is
    /// sorted before the cut, so a toolbar or a sidebar never pushes the content out.
    public static func table(of app: NSRunningApplication?, mapping: Mapping?, limit: Int = ElementOrdering.defaultLimit)
        -> (entries: [ElementEntry<AXNode>], truncated: Bool)
    {
        let t = read(of: app, mapping: mapping, limit: limit)
        return (t.entries, t.truncated)
    }

    /// `table`, and with it the counts of an empty walk (nil when something was listed), for the list that is sent.
    static func read(of app: NSRunningApplication?, mapping: Mapping?, limit: Int = ElementOrdering.defaultLimit)
        -> (entries: [ElementEntry<AXNode>], truncated: Bool, nothing: NothingListed?)
    {
        let (_, found, cut, focused, nothing) = AXSearch.collect(of: app, mapping: mapping, limit: 4000, maxNodes: 4000, enoughMain: enoughMain)
        let listed = found.map {
            ElementEntry(info: $0.info, actionable: actionable.contains($0.info.role), snapshot: $0.snapshot, ref: $0.node, inMain: $0.inMain)
        }
        let entries = focused.map { f in ElementOrdering.marking(listed) { CFEqual($0.element, f) } } ?? listed
        let (numbered, over) = ElementOrdering.numbered(entries, limit: limit)
        return (numbered, over || cut, nothing)
    }
}
