import Foundation
import Testing
@testable import FreefallClient

/// What is Freefall's own voice and what is his stop word, while it speaks.
@Suite struct StopOverTests {
    @Test func aStopWordInItsOwnLineOrOnlyTheStartOfOneIsNeverHis() {
        #expect(Speech.stopOver("found three tabs stop", voice: "Found three tabs.") == "stop")
        #expect(Speech.stopOver("opening no", voice: "Opening Notes.") == nil)  // half-heard "Notes"
        #expect(Speech.stopOver("i cancel", voice: "I cancelled it.") == nil)
    }

    @Test func aLineThatEndedStaysItsVoiceForAWhileThenGoes() {
        var lines = SpokenLines()
        let a = ObjectIdentifier(NSObject()), b = ObjectIdentifier(NSObject())
        lines.add("Closing the first one now.", a, at: 0)
        lines.add("Should I close them?", b, at: 0)
        lines.end(a, at: 1)  // its echo lags: "no" is still the first line's
        #expect(Speech.stopOver("should i close them no", voice: lines.text(at: 1.6)) == nil)
        lines.end(b, at: 2)
        #expect(!lines.text(at: 2 + SpokenLines.echoSeconds + 0.1).contains("Should"))
    }
}
