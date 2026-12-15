// Pids are ones that do not exist, so the AX reads touch no real app; preferAX off, RecordingPoster: nothing reaches the OS.
import Testing
@testable import FreefallClient
@testable import FreefallCore

@Suite struct OpenedAppEndsOnClickTests {
    @Test func aClickOnAnotherAppEndsTheOpenedApp() {
        let e = Executor(mode: .background, poster: RecordingPoster())
        e.preferAX = false
        e.frontmostPID = { 999_998 }
        e.ownerAt = { _ in .app(999_998) }
        e.opened = OpenedApp(pid: 999_997, frontAtOpen: 999_998)  // opened in the background earlier
        let m = Mapping(shotW: 100, shotH: 100, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 100, heightPt: 100, scale: 1))
        _ = e.execute(.click(x: 10, y: 10, button: .left, count: 1), mapping: m)
        #expect(e.targetPID(at: nil) == 999_998)  // he clicked the front app: keys follow it, not the old opened app
    }
}
