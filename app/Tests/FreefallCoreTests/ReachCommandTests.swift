import Testing
@testable import FreefallCore

/// `menu` acts, `find file` reads (the lines themselves are rows in protocol/commands.cases.json).
@Suite struct ReachCommandTests {
    @Test func aMenuRunActsAndAFileSearchOnlyReads() {
        let c = Command.menuRun(spec: "File > Save")
        #expect(c.isMutating && !Command.findFile(name: "x").isMutating && !c.isGuideSafe)
    }
}
