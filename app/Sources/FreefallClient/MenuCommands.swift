import AppKit
import ApplicationServices
import FreefallCore

/// One menu item of the front app: its titles from the menu bar down, whether it is enabled, and its shortcut.
public struct MenuCommand: Equatable, Sendable {
    public var path: [String]
    public var keys: String?
    public var enabled: Bool
}

/// Reads an app's menu bar for `ax.menu`. The menus are only read, never opened or pressed.
public enum MenuCommands {
    public static let maxItems = 400
    public static let timeLimit: Duration = .milliseconds(300)

    public static func read(of app: NSRunningApplication?) -> [MenuCommand] {
        guard let app else { return [] }
        let deadline = ContinuousClock.now + timeLimit
        guard let bar = AXNode.application(pid: app.processIdentifier).node(kAXMenuBarAttribute) else { return [] }
        var out: [MenuCommand] = []
        // The first menu is the Apple menu: only the items that end the session are read, and first so the cap keeps them.
        walk(Array(bar.children.prefix(1)), path: [], deadline: deadline, into: &out, keep: endsSession)
        walk(Array(bar.children.dropFirst()), path: [], deadline: deadline, into: &out)
        return out
    }

    private static let sessionEnds: Set<String> = [
        "logout", "signout", "cerrarsesion", "restart", "reiniciar", "shutdown", "apagar", "emptytrash", "emptybin",
        "vaciarpapelera",
    ]

    /// The same whole-word reading as the brain's guard: single words, neighbouring pairs and the joined name.
    static func endsSession(_ title: String) -> Bool {
        let words = title.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: nil)
            .split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
        return !sessionEnds.isDisjoint(with: words + zip(words, words.dropFirst()).map { $0 + $1 } + [words.joined()])
    }

    private static func walk(_ items: [AXNode], path: [String], deadline: ContinuousClock.Instant, into out: inout [MenuCommand],
                             keep: (String) -> Bool = { _ in true }) {
        for item in items {
            guard out.count < maxItems, .now < deadline else { return }
            let title = item.title
            if title.isEmpty { continue }  // separator
            let here = path + [title]
            if let menu = item.children.first(where: { $0.role == kAXMenuRole }), path.isEmpty || keep(title) {  // Apple walk: no submenus
                walk(menu.children, path: here, deadline: deadline, into: &out, keep: keep)
            } else if !path.isEmpty, keep(title) {
                out.append(MenuCommand(path: here, keys: shortcut(of: item), enabled: item.enabled))
            }
        }
    }

    private static func shortcut(of item: AXNode) -> String? {
        func number(_ name: String) -> Int? { (item.attr(name) as? NSNumber)?.intValue }
        return MenuShortcut.combo(
            char: item.string(kAXMenuItemCmdCharAttribute), modifiers: number(kAXMenuItemCmdModifiersAttribute),
            virtualKey: number(kAXMenuItemCmdVirtualKeyAttribute), glyph: number(kAXMenuItemCmdGlyphAttribute))
    }
}
