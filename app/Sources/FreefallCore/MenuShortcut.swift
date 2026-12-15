import Foundation

/// A menu item's key equivalent (`AXMenuItemCmd*`) as a Freefall combo such as "cmd+shift+t".
public enum MenuShortcut {
    /// Bit 3 of `AXMenuItemCmdModifiers` means "no command key"; the lower bits add shift, option, control, and bit 5 is fn.
    private static let noCommand = 8
    private static let modifierBits: [(bit: Int, name: String)] = [(16, "fn"), (4, "control"), (2, "option"), (1, "shift")]

    private static let namesByCode: [Int: String] = Dictionary(
        Keys.codes.filter { !Keys.isModifier($0.key) && $0.key != "+" }.map { (Int($0.value), $0.key) },
        uniquingKeysWith: { first, _ in first })

    // Carbon menu glyphs, used only when the item gives no virtual key.
    private static let namesByGlyph: [Int: String] = [
        0x04: "return", 0x09: "space", 0x0A: "forwarddelete", 0x0B: "return", 0x0C: "return", 0x17: "delete",
        0x1B: "escape", 0x62: "pageup", 0x64: "left", 0x65: "right", 0x66: "home", 0x67: "help", 0x68: "up",
        0x69: "end", 0x6A: "down", 0x6B: "pagedown",
    ]

    /// nil when the item has no shortcut or its key is not one Freefall can press.
    public static func combo(char: String?, modifiers: Int?, virtualKey: Int?, glyph: Int?) -> String? {
        guard let key = keyName(char: char ?? "", virtualKey: virtualKey, glyph: glyph) else { return nil }
        let bits = modifiers ?? 0
        let mods = (bits & noCommand == 0 ? ["cmd"] : []) + modifierBits.filter { bits & $0.bit != 0 }.map(\.name)
        return (mods + [key]).joined(separator: "+")
    }

    private static func keyName(char: String, virtualKey: Int?, glyph: Int?) -> String? {
        if let name = Keys.normalize(char) { return name }
        if let code = virtualKey, let name = namesByCode[code] { return name }
        guard let glyph else { return nil }
        if (0x6F...0x7A).contains(glyph) { return "f\(glyph - 0x6E)" }
        return namesByGlyph[glyph]
    }
}
