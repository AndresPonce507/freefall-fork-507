import AppKit
import ApplicationServices

public enum MenuRunResult: Equatable, Sendable {
    case pressed([String])
    case disabled([String])
    case failed([String])
    case notFound

    public var message: String {
        switch self {
        case .pressed(let path): "pressed \(path.joined(separator: " > "))"
        case .disabled(let path): "\(path.joined(separator: " > ")) is disabled right now"
        case .failed(let path): "could not press \(path.joined(separator: " > "))"
        case .notFound: "no such menu item"
        }
    }
}

/// One item of the menu bar, read when asked: its title, whether it is on, its submenu (nil for an item that runs), and how it is pressed.
struct MenuEntry {
    var title: String
    var enabled: Bool
    var submenu: () -> [MenuEntry]?
    var press: () -> AXError
}

extension MenuEntry {
    init(_ node: AXNode) {
        self.init(title: node.title, enabled: node.enabled,
                  submenu: { node.children.first(where: { $0.role == kAXMenuRole }).map { $0.children.map(MenuEntry.init) } },
                  press: { node.perform(kAXPressAction) })
    }
}

/// `menu "File > Export as PDF…"`: walks the menu bar by that path and presses the item with AXPress. No menu is opened by hand.
/// The path is followed title by title, not looked up in a snapshot, so no cap on a big app's menus can hide an item.
public enum MenuRun {
    public static func run(_ spec: String, app: NSRunningApplication?) -> MenuRunResult {
        guard let app, let bar = AXNode.application(pid: app.processIdentifier).node(kAXMenuBarAttribute) else { return .notFound }
        // The Apple menu holds Shut Down and Force Quit, so it is never a target.
        return run(spec, in: bar.children.dropFirst().map(MenuEntry.init))
    }

    static func run(_ spec: String, in bar: [MenuEntry]) -> MenuRunResult {
        let wanted = spec.split(separator: ">", omittingEmptySubsequences: false).map { normalize(String($0)) }
        guard wanted.first != "apple", !wanted.contains("") else { return .notFound }
        var level = bar
        var path: [String] = []
        for (depth, title) in wanted.enumerated() {
            guard let item = level.first(where: { normalize($0.title) == title }) else { return .notFound }
            path.append(item.title)
            if depth < wanted.count - 1 {
                guard let next = item.submenu() else { return .notFound }
                level = next
                continue
            }
            guard item.submenu() == nil else { return .notFound }
            guard item.enabled else { return .disabled(path) }
            let result = item.press()
            // A late reply (a sheet opened) means the press landed: never report it as failed, or the brain presses again.
            return result == .success || result == .cannotComplete ? .pressed(path) : .failed(path)
        }
        return .notFound
    }

    /// Case, spacing and a trailing ellipsis do not matter.
    private static func normalize(_ title: String) -> String {
        var text = title.lowercased().split(whereSeparator: \.isWhitespace).joined(separator: " ")
        for ellipsis in ["…", "..."] where text.hasSuffix(ellipsis) { text = String(text.dropLast(ellipsis.count)) }
        return text.trimmingCharacters(in: .whitespaces)
    }
}
