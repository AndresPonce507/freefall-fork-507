import AppKit
import SwiftUI
import Testing
@testable import FreefallClient

/// The question in the top capsule: how it reads, that it shows whole, who can answer it and when.
@MainActor @Suite(.serialized) struct TopQuestionTests {
    private func capsule(_ summary: String) -> CGSize {
        let m = BuddyModel()
        m.requestConfirm(id: "c1", summary: summary, countdown: 10)
        return NSHostingView(rootView: TopIcon(model: m, time: 0)).fittingSize
    }

    @Test func theQuestionEndsWithAQuestionMarkOffersNoAndYesAndNeverPromisesItWillHappenByItself() {
        let w = ConfirmPill.words(summary: "Press Send in Mail to Maria Lopez.")
        #expect(w.shown == "Press Send in Mail to Maria Lopez?" && w.spoken.contains("Click Yes"))
        #expect([w.no, w.yes] == ["No", "Yes"])
        for text in [w.shown, w.spoken] {
            #expect(!text.contains(" in 10") && !text.localizedCaseInsensitiveContains("second") && !text.localizedCaseInsensitiveContains("automatic"))
        }
    }

    @Test func aLongQuestionShowsEveryWordOnUpToFourLines() {
        let one = capsule("Press Send").height
        let address = "Press Send in Mail to Maria Lopez at maria.lopez@example-company.com with the invoice for $4,500.00 attached and the subject Final invoice for the December project work"
        let most = String(repeating: "Press Search now ", count: 40)  // 300 characters after the model's cut
        #expect(capsule(address).width <= 720 + 200)  // wrapped, not one 1000 pt line
        #expect(capsule(most).height > one + 10 && capsule(most).height <= one + 3 * 16 + 12)  // three lines, none cut
    }

    @Test func returnNeverAnswersAQuestionAndEscapeAnswersNo() {
        let m = BuddyModel()
        var replies: [String] = []
        m.onConfirm = { id, ok in replies.append("\(id) \(ok)") }
        m.requestConfirm(id: "a", summary: "Press Send", countdown: 60)
        m.requestConfirm(id: "b", summary: "Press Send", countdown: 60)
        #expect(ConfirmPill.yesKey == nil && ConfirmPill.noKey == .cancelAction)  // Return has no key to press
        #expect(replies.isEmpty && m.confirm?.id == "a")
        m.declineAll()  // Esc and stop
        #expect(replies == ["a false", "b false"] && m.confirm == nil)
    }

    @Test func aSecondQuestionWaitsAndAClickAnswersOnlyAQuestionThatHasBeenUpAMoment() {
        let m = BuddyModel()
        var replies: [String] = []
        m.onConfirm = { id, ok in replies.append("\(id) \(ok)") }
        m.requestConfirm(id: "a", summary: "Press Send", countdown: 10)
        m.requestConfirm(id: "b", summary: "Type hello", countdown: 10)
        #expect(m.confirm?.id == "a")
        let a = m.confirm!
        m.tapConfirm(true, at: a.start + 0.2)  // too soon: meant for what was there before
        m.tapConfirm(true, at: a.start + 10)  // the same moment the countdown ends
        #expect(replies.isEmpty)
        m.tapConfirm(true, at: a.start + 1)
        #expect(replies == ["a true"] && m.confirm?.id == "b")
        let b = m.confirm!
        #expect(b.start >= a.start && b.remaining(at: b.start) == 10)  // counts down only from when it shows
        m.tapConfirm(false, at: b.start + 0.1)  // a click meant for the first
        #expect(m.confirm?.id == "b")
        m.dropConfirm()
        #expect(m.confirm == nil && m.queued.isEmpty)
    }
}
