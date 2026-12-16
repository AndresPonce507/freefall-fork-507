import Testing
@testable import FreefallClient
@testable import FreefallCore

// Fakes only: RecordingPoster posts nothing.
@Suite(.serialized) struct OwnShortcutTests {
    private func drive(_ mode: InputMode, _ keys: [String]) -> (ok: Bool, log: [(OSEvent, PostTarget)], own: Bool) {
        let poster = RecordingPoster()
        let e = Executor(mode: mode, poster: poster)
        e.frontmostPID = { 999_998 }
        OwnShortcut.reset()
        let ok = e.execute(.press(keys: keys), mapping: nil).ok
        return (ok, poster.log, OwnShortcut.isOwn())
    }

    @Test func aCommandRInDriveIsPostedToTheAppInFrontNotToTheHotKey() {
        let r = drive(.drive, ["cmd", "r"])
        let presses = r.log.filter { $0.0.key == "r" }
        #expect(r.ok && presses.count == 2 && presses.allSatisfy { $0.1 == .process(999_998) })
        #expect(drive(.drive, ["cmd", "t"]).log.allSatisfy { $0.1 == .system })
    }

    @Test func otherKeysAndBackgroundModeAreNeverMarked() {
        #expect(!drive(.drive, ["cmd", "t"]).own)
        #expect(!drive(.background, ["cmd", "r"]).own)
    }
}
