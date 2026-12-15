import Foundation
import Testing
@testable import FreefallClient

/// A web address opens in the front app when that app can open it, else in the default browser: a fake workspace, nothing opens.
@Suite struct OpenWebTests {
    let chrome = URL(fileURLWithPath: "/Applications/Google Chrome.app", isDirectory: true)
    let safari = URL(fileURLWithPath: "/Applications/Safari.app", isDirectory: true)
    let notes = URL(fileURLWithPath: "/System/Applications/Notes.app", isDirectory: true)
    let page = URL(string: "https://bloomberg.com")!

    @Test func aWebAddressOpensInTheFrontAppOnlyWhenThatAppIsABrowser() {
        let e = Executor(mode: .background)
        e.webHandlers = { _ in [self.safari, self.chrome] }
        e.frontApp = { self.chrome }
        #expect(e.webApp(for: page) == chrome)
        e.frontApp = { self.notes }
        #expect(e.webApp(for: page) == nil)
        e.frontApp = { nil }
        #expect(e.webApp(for: page) == nil)
    }
}
