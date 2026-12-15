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

/// `menu "File > Export as PDF…"`: finds the item in the menu snapshot, then presses it with AXPress. No menu is opened by hand.
public enum MenuRun {
    public static func run(_ spec: String, app: NSRunningApplication?) -> MenuRunResult {
        guard let app else { return .notFound }
        return run(spec, items: MenuCommands.read(of: app)) { press($0, in: app) }
    }

    static func run(_ spec: String, items: [MenuCommand], press: ([String]) -> AXError) -> MenuRunResult {
        let wanted = spec.split(separator: ">", omittingEmptySubsequences: false).map { normalize(String($0)) }
        // The Apple menu holds Shut Down and Force Quit, so it is never a target.
        guard wanted.first != "apple", let item = items.first(where: { $0.path.map(normalize) == wanted }) else { return .notFound }
        guard item.enabled else { return .disabled(item.path) }
        let result = press(item.path)
        // A late reply (a sheet opened) means the press landed: never report it as failed, or the brain presses again.
        return result == .success || result == .cannotComplete ? .pressed(item.path) : .failed(item.path)
    }

    /// Case, spacing and a trailing ellipsis do not matter.
    private static func normalize(_ title: String) -> String {
        var text = title.lowercased().split(whereSeparator: \.isWhitespace).joined(separator: " ")
        for ellipsis in ["…", "..."] where text.hasSuffix(ellipsis) { text = String(text.dropLast(ellipsis.count)) }
        return text.trimmingCharacters(in: .whitespaces)
    }

    private static func press(_ path: [String], in app: NSRunningApplication) -> AXError {
        guard var level = AXNode.application(pid: app.processIdentifier).node(kAXMenuBarAttribute)?.children.dropFirst().map({ $0 }) else { return .failure }
        for (depth, title) in path.enumerated() {
            guard let item = level.first(where: { $0.title == title }) else { return .failure }
            if depth == path.count - 1 { return item.perform(kAXPressAction) }
            level = item.children.first(where: { $0.role == kAXMenuRole })?.children ?? []
        }
        return .failure
    }
}
