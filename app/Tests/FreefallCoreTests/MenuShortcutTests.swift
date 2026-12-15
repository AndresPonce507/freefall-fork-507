import Testing
@testable import FreefallCore

@Suite struct MenuShortcutTests {
    private func combo(_ char: String? = nil, _ mods: Int? = 0, vk: Int? = nil, glyph: Int? = nil) -> String? {
        MenuShortcut.combo(char: char, modifiers: mods, virtualKey: vk, glyph: glyph)
    }

    @Test func plainShiftedOptionAndControlShortcuts() {
        #expect(combo("n") == "cmd+n")
        #expect(combo("T", 1) == "cmd+shift+t")
        #expect(combo("i", 2) == "cmd+option+i")
        #expect(combo("f", 4) == "cmd+control+f")
        #expect(combo("z", 3) == "cmd+option+shift+z")
        #expect(combo("+") == "cmd++")
        #expect(Keys.parseCombo(combo("T", 1) ?? "") == ["cmd", "shift", "t"])
    }

    @Test func noCommandKeyItemsDropCmd() {
        #expect(combo("w", 10) == "option+w")
        #expect(combo(nil, 8, vk: 122) == "f1")
    }

    @Test func arrowDeleteAndFunctionKeys() {
        #expect(combo("", 0, vk: 123) == "cmd+left")
        #expect(combo("", 1, vk: 126) == "cmd+shift+up")
        #expect(combo("", 0, vk: 51) == "cmd+delete")
        #expect(combo(nil, 8, glyph: 0x70) == "f2")
        #expect(combo(nil, 0, glyph: 0x6A) == "cmd+down")
    }

    @Test func itemWithoutShortcutHasNoKeys() {
        #expect(combo() == nil)
        #expect(combo("", nil) == nil)
        #expect(combo("é") == nil)
    }

    // Raw values read from Finder and Chrome on macOS 26.
    @Test func specialKeysFallBackToTheVirtualKeyWhenTheCharIsNotAKeyName() {
        #expect(combo("\u{08}", 0, vk: 51, glyph: 23) == "cmd+delete")
        #expect(combo("\u{F700}", 0, vk: 126, glyph: 104) == "cmd+up")
        #expect(combo("\t", 12, vk: 48, glyph: 2) == "control+tab")
        #expect(combo("⎋", 2, vk: 53, glyph: 27) == "cmd+option+escape")
    }

    @Test func functionModifierBitIsKept() {
        #expect(combo(nil, 28, vk: 123) == "fn+control+left")
        #expect(Keys.parseCombo("fn+control+left") == ["fn", "control", "left"])
    }
}
