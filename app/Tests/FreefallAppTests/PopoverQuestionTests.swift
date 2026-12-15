import AppKit
import FreefallClient
import SwiftUI
import Testing
@testable import FreefallApp
@testable import FreefallClient

private func popoverHeight(_ state: AppState) -> CGFloat { NSHostingView(rootView: PopoverView(state: state)).fittingSize.height }

/// The failure: the popover said "Waiting for you" with a Stop and nothing else. Now the question and its buttons are on its task card.
@MainActor @Test func a_waiting_question_is_in_the_popover_with_its_buttons() {
    let app = AppState()
    let before = popoverHeight(app)
    app.overlay.model.requestConfirm(id: "c1", summary: "Delete the file", countdown: 60)
    let q = QuestionCard.content(for: app.overlay.model.confirm!)
    #expect(q.headline == "Delete the file?" && q.answers == [.no, .yes])
    #expect(popoverHeight(app) > before + 44, "the question and its buttons are not drawn in the popover")
}

/// One question, one answer, wherever he clicks: a repeat or a stale click (the question was swapped) answers nothing.
@MainActor @Test func an_answer_there_is_the_same_single_answer() {
    let model = BuddyModel()
    var answers: [String] = []
    model.onConfirm = { id, ok in answers.append("\(id):\(ok)") }
    model.requestConfirm(id: "c1", summary: "Delete the file", countdown: 60)
    model.requestConfirm(id: "c2", summary: "Empty the trash", countdown: 60)
    let later = BuddyModel.now + 1
    QuestionCard.answer(.yes, shown: "c1", on: model, at: later)
    QuestionCard.answer(.yes, shown: "c1", on: model, at: later)  // double click, or the card still showing c1
    #expect(answers == ["c1:true"] && model.confirm?.id == "c2", "answered twice, or the swapped question was answered by a click meant for the old one")
    QuestionCard.answer(.no, shown: "c2", on: model, at: later + 1)
    #expect(answers == ["c1:true", "c2:false"])
}

/// A four-second countdown shows its words and only Stop; Yes does nothing, Stop ends it, and the popover never makes it count.
@MainActor @Test func a_countdown_in_the_popover_offers_only_stop() {
    let app = AppState()
    let model = app.overlay.model
    var answers: [String] = []
    model.onConfirm = { id, ok in answers.append("\(id):\(ok)") }
    model.sessionLive = { true }
    model.requestConfirm(id: "a1", summary: "Press Return to send", countdown: 4, auto: true)
    let q = QuestionCard.content(for: model.confirm!)
    #expect(q.headline == "Sending in 4" && q.answers == [.stop])
    _ = popoverHeight(app)
    for i in 1...10 { model.advance(pointer: .zero, now: BuddyModel.now + Double(i)) }
    #expect(model.pillRect == nil && model.confirm?.seen == 0, "the popover being open made it count")
    QuestionCard.answer(.yes, shown: "a1", on: model)  // no Yes on a countdown
    #expect(answers.isEmpty && model.confirm != nil)
    QuestionCard.answer(.stop, shown: "a1", on: model)
    #expect(answers == ["a1:false"])
}
