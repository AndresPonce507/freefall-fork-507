import Testing
@testable import FreefallClient

/// Pure: how the recogniser's partial and final pieces become one utterance.
@Suite struct UtteranceTextTests {
    @Test func aNewerPartialReplacesTheOlderOne() {
        var u = UtteranceText()
        u.hear("scroll", final: false, at: 0)
        u.hear("scroll down", final: false, at: 0.2)
        #expect(u.text == "scroll down")
    }

    @Test func aFinalPieceStaysWhenANewPartialFollows() {
        var u = UtteranceText()
        u.hear("open Safari", final: true, at: 0)
        u.hear("and search", final: false, at: 0.3)
        #expect(u.text == "open Safari and search")
        u.hear("and search for cats", final: false, at: 0.5)
        #expect(u.text == "open Safari and search for cats")
    }

    @Test func quietEndsTheUtteranceAndTheNextOneStarts() {
        var u = UtteranceText()
        u.hear("scroll down", final: false, at: 1.0)
        u.hear("scroll down", final: true, at: 1.3)  // same words: not a new word
        #expect(u.endIfQuiet(at: 1.69) == nil)
        #expect(u.endIfQuiet(at: 1.7) == "scroll down")
        #expect(u.text.isEmpty)
        u.hear("click reply", final: false, at: 2.0)
        #expect(u.text == "click reply")
        // A word that cannot end a sentence waits 1.5 s.
        u.hear("click reply and", final: false, at: 3.0)
        #expect(u.endIfQuiet(at: 4.49) == nil && u.endIfQuiet(at: 4.5) == "click reply and")
    }

    @Test func finishWithNothingSaidReportsNothing() {
        var u = UtteranceText()
        #expect(u.finish() == nil)
        u.hear("  ", final: false, at: 0)
        #expect(u.finish() == nil && u.endIfQuiet(at: 9) == nil)
        u.hear("hello", final: false, at: 1)
        #expect(u.finish() == "hello" && u.text.isEmpty)
    }

    @Test func wordsAfterWhichHeGoesOnKeepTheSentenceOpen() {
        for word in ["say", "tell", "type", "write", "that", "him", "her", "them"] {
            var u = UtteranceText()
            u.hear("send a note and \(word)", final: false, at: 0)
            #expect(u.endIfQuiet(at: 1.0) == nil, "\(word)")
        }
    }
}
