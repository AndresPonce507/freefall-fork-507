import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// r6: "Open Chrome" and "go to bloomberg.com" in Background (the app's default mode) must bring the app or page forward,
/// or he sees nothing happen. A fake workspace: nothing opens.
@Suite struct R6OpenComesForwardTests {
    @Test func anOpenHeAskedForComesForwardInBackgroundMode() {
        var activated: [Bool] = []
        let e = Executor(mode: .background)
        e.resolveOpen = { name in name.hasPrefix("https://") ? .web(url: name) : .app(path: "/Applications/Google Chrome.app") }
        e.performOpen = { _, activate in activated.append(activate); return nil }
        e.openSleep = { _ in }
        _ = e.execute(.open(target: "Chrome"), mapping: nil)
        _ = e.execute(.open(target: "https://bloomberg.com"), mapping: nil)
        #expect(activated == [true, true], "Background opened Chrome and the page behind the app in front")
    }
}
