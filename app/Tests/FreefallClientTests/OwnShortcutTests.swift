import Testing
@testable import FreefallClient
@testable import FreefallCore

// Fakes only: RecordingPoster posts nothing.
@Suite(.serialized) struct OwnShortcutTests {
    private func drive(_ mode: InputMode, _ keys: [String]) -> (ok: Bool, log: [OSEvent], own: Bool) {
        let poster = RecordingPoster()
        let e = Executor(mode: mode, poster: poster)
        e.frontmostPID = { 999_998 }
        OwnShortcut.reset()
        let ok = e.execute(.press(keys: keys), mapping: nil).ok
        return (ok, poster.log.map(\.0), OwnShortcut.isOwn())
    }

    @Test func aCommandRThatFreefallPressesIsMarkedOwnAndStillReachesTheAppInFront() {
        let r = drive(.drive, ["cmd", "r"])
        #expect(r.ok && r.own)
        #expect(r.log.contains { $0.kind == .keyDown && $0.key == "r" && $0.flags & Keys.flags(for: ["cmd"]) != 0 })
    }

    @Test func otherKeysAndBackgroundModeAreNeverMarked() {
        #expect(!drive(.drive, ["cmd", "t"]).own)
        #expect(!drive(.background, ["cmd", "r"]).own)
    }
}
