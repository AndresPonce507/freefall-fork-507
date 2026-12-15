import Testing
@testable import FreefallClient
@testable import FreefallCore

@Suite struct DriveKeysFailClosedTests {
    @Test func driveKeysAreRefusedWhenTheRightAppCannotBeKnown() {
        // Private mode: the target app is not running; keys must not reach whatever is in front.
        let p1 = RecordingPoster()
        let a = Executor(mode: .drive, targetApp: "com.example.not-running.review", poster: p1)
        a.frontmostPID = { 999_998 }
        #expect(!a.execute(.type(text: "hi"), mapping: nil).ok && p1.log.isEmpty)
        // No app in front at all: refuse rather than post blind.
        let p2 = RecordingPoster()
        let b = Executor(mode: .drive, poster: p2)
        b.frontmostPID = { nil }
        #expect(!b.execute(.type(text: "hi"), mapping: nil).ok && p2.log.isEmpty)
    }
}
