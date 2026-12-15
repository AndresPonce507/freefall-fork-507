import Testing
@testable import FreefallClient
@Suite struct MenuCommandsTests {
    @Test func theAppleMenuKeepsOnlyItemsThatEndTheSession() {
        let ends = ["Restart…", "Shut Down…", "Log Out Alex…", "Cerrar sesión…", "Apagar…", "Empty Trash…"]
        #expect((ends + ["About This Mac", "Force Quit…", "Sleep", "Lock Screen"]).filter(MenuCommands.endsSession) == ends)
    }
}
