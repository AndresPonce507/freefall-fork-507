import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Review r8-see-page F1: once the retries are spent, a still screen with nothing listed is not read again on every
/// heartbeat, and the list he has (OCR words included) is not replaced by a fresh empty one each time.
@Suite(.serialized) struct EmptyListHoldsTests {
    let see = SeePageTests()

    @Test func aStillScreenWithNothingListedIsNotReadEveryHeartbeat() {
        let (s, mac, clock, reads) = see.rig { _ in false }
        defer { withExtendedLifetime(s) {} }
        for _ in 0..<50 where !clock.waits.isEmpty { clock.fire() }
        let spent = reads(), full = see.lists(mac).filter { $0.unchanged != true }.count
        for seq in UInt32(2)...6 {  // five heartbeats, one per second in the app; the screen did not change
            clock.now += 2.5
            s.front.sent(see.base.frame(seq, changed: []))
            for _ in 0..<5 where !clock.waits.isEmpty { clock.fire() }
        }
        #expect(reads() == spent)
        #expect(see.lists(mac).filter { $0.unchanged != true }.count == full)
    }
}
