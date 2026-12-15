import Foundation
import Testing
@testable import FreefallClient

/// Stop never waits for an `open`: fake clock, fake window lookup, nothing launched.
@Suite struct OpenStopTests {
    func executor() -> Executor {
        let e = Executor(mode: .background)
        e.resolveOpen = { _ in .app(path: "/tmp/FixtureApp.app") }
        e.performOpen = { _, _ in nil }
        e.openedPID = { _ in nil }
        e.hasWindow = { _ in false }
        return e
    }

    @Test func aStopEndsAnOpenAtOnce() {
        let e = executor()
        var looks = 0
        e.openSleep = { _ in looks += 1; if looks == 2 { e.stopOpen() } }
        let out = e.execute(.open(target: "x"), mapping: nil)
        #expect(!out.ok && out.error == "stopped" && looks == 2 && e.opened == nil)

        // The 5 s launch wait ends on the first slice (a broken stop would sit out the whole 5 s).
        e.openStop.arm()
        e.stopOpen()
        #expect(e.awaitLaunch(DispatchSemaphore(value: 0), slice: 0.001) == "stopped")
    }

    @Test func anOpenThatIsNotStoppedStillWaitsForItsWindow() {
        let e = executor()
        e.stopOpen(); e.openStop.arm()  // a Stop with no open waiting must not poison the next one: the session arms each open
        var looks = 0
        e.openedPID = { _ in 42 }
        e.hasWindow = { _ in looks >= 3 }
        e.openSleep = { _ in looks += 1 }
        let out = e.execute(.open(target: "x"), mapping: nil)
        #expect(out.ok && looks == 3 && e.opened?.pid == 42)
    }
}
