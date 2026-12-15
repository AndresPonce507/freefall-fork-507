import Testing
@testable import FreefallClient

/// What he is told when a language he uses has no dictation installed. Pure: the Mac's state is passed in.
@Suite struct EarNoticeTests {
    @Test func aMissingLanguageIsNamedAndNothingIsDownloaded() {
        #expect(
            Ears.sentence(hears: ["English"], missing: ["Spanish"])
                == "Freefall hears English only. To speak Spanish, add it in System Settings > Keyboard > Dictation.")
        #expect(Ears.sentence(hears: ["English"], missing: []) == nil)
        #expect(  // no dictation language at all
            Ears.sentence(hears: [], missing: ["English", "Spanish"])
                == "To speak English and Spanish, add them in System Settings > Keyboard > Dictation.")
    }

    @Test func an_ear_that_ends_without_an_error_is_replaced() {
        #expect(Ears.endFailure(nil, asked: false) is EarEnded)  // by itself: failed
        #expect(Ears.endFailure(nil, asked: true) == nil)  // the second press asked for it
    }
}
