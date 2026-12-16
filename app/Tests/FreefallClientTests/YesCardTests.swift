import Foundation
import Testing
import FreefallCore
@testable import FreefallClient

/// The Yes card: said once with a cue, the cue again at 20 s, and what he wrote shown on the card only.
@MainActor @Suite(.serialized) struct YesCardTests {
    @Test func aQuestionIsSpokenOnceWithACueAndTheCueComesOnceMoreAtTwentySeconds() {
        let m = BuddyModel()
        var spoken: [String] = []
        var cues = 0
        m.onCountdown = { spoken.append($0) }
        m.chime = { cues += 1 }
        m.requestConfirm(id: "q", summary: "Press the button \"Send\" in Mail", countdown: 60)
        let t0 = m.confirm!.start
        #expect(spoken.count == 1 && spoken[0].contains("Click Yes") && cues == 1)
        m.advance(pointer: .zero, now: t0 + 10)
        #expect(cues == 1)
        m.advance(pointer: .zero, now: t0 + 20.5)
        m.advance(pointer: .zero, now: t0 + 30)  // once, not every step
        #expect(cues == 2 && spoken.count == 1)
        m.requestConfirm(id: "a", summary: "press return", countdown: 4, auto: true)  // waits its turn: a countdown makes no cue
        m.answerConfirm(false)
        #expect(cues == 2)
    }

    @Test func whatHeWroteIsOnTheCardAndNeverInTheWordsSpokenOrAnnounced() {
        let m = BuddyModel()
        var spoken: [String] = []
        m.onCountdown = { spoken.append($0) }
        let r = ConfirmRequest(confirmID: "q", cmdID: nil, summary: "Press the button \"Send\" in Mail", countdown: 60, detail: "maria@example.com")
        m.requestConfirm(id: r.confirm_id, summary: r.summary, countdown: r.countdown_s, detail: r.detail ?? "")
        #expect(m.confirm?.detail == "maria@example.com")
        #expect(!spoken.joined().localizedCaseInsensitiveContains("maria"))
    }
}
