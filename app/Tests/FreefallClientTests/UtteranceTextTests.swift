import Foundation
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

    /// Whether `words`, quiet for `wait` seconds, ends the utterance.
    private func endsAt(_ words: String, after wait: TimeInterval) -> Bool {
        var u = UtteranceText()
        u.hear(words, final: false, at: 0)
        return u.endIfQuiet(at: wait) != nil
    }

    @Test func anUnfinishedThoughtIsGivenTime() {
        for words in ["I need you to", "Can you", "okay so", "Scroll", "quiero que", "abre el correo para", "I want", "I need you", "I want you"] {
            #expect(!endsAt(words, after: 2.9) && endsAt(words, after: 3.0), "\(words)")
        }
        var u = UtteranceText()  // he finishes the sentence at 2.5 s: the new words get their own, shorter wait
        u.hear("I need you to", final: false, at: 0)
        u.hear("I need you to click reply", final: false, at: 2.5)
        #expect(u.endIfQuiet(at: 3.5) == nil && u.endIfQuiet(at: 3.6) == "I need you to click reply")
    }

    @Test func aWholeCommandStillEndsQuickly() {
        for words in ["scroll down", "next tab", "open Safari", "go back", "play", "scroll down please", "reload", "abre Safari", "nueva pestaña", "baja"] { #expect(endsAt(words, after: 0.7), "\(words)") }
        let whole = ["click reply", "turn it on", "zoom in", "log in", "what is this", "close this", "look at this", "thank you", "here we go"]
        for words in whole + ["turn it off por favor"] {  // whole with their last word: not 3 s
            #expect(!endsAt(words, after: 1.0) && endsAt(words, after: 1.1), "\(words)")
        }
    }

    @Test func aBareVerbAndThatEndsInOneSecondNotThree() {
        for words in ["click that", "open that", "Close that", "copy that", "click on that", "delete them", "click the button that"] {
            let plain = words != "click the button that"
            #expect(plain ? endsAt(words, after: 1.1) && !endsAt(words, after: 1.0) : !endsAt(words, after: 2.9), "\(words)")
        }
    }

    @Test func stopWordsEndAtOnce() {
        for words in ["stop", "No", "para", "cancela", "never mind", "stop please", "alto", "ya basta", "Déjalo", "cancela eso", "wait a second", "Don’t send it", "that’s enough"] { #expect(endsAt(words, after: 0.5) && UtteranceText.isStop(words), "\(words)") }
    }
}
