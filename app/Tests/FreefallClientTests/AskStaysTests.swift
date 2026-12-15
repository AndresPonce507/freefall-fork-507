import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// A question he has not answered stays up; only he, its countdown, a stop or the engine moving on ends it.
@MainActor @Suite(.serialized) struct AskStaysTests {
    final class Rig {
        let s: ClientSession
        var replies: [String] = []
        var model: BuddyModel { s.overlay!.model }
        init() {
            s = ClientSession(config: SessionConfig(), overlay: OverlayController())
            s.overlay!.model.onConfirm = { [unowned self] id, ok in replies.append("\(id) \(ok)") }
        }
        func hear<T: Encodable>(_ type: String, _ payload: T) {
            s.handle(Envelope(type: type, ts: 0, data: (try? JSONValue.from(payload)) ?? [:]))
        }
        func label(_ text: String) { hear(EventType.labelUpdated, LabelUpdated(label: text)) }
        /// The engine's order: the label, then the question.
        func ask(_ id: String = "q1") {
            label("Waiting for you")
            hear(EventType.confirmRequest, ConfirmRequest(confirmID: id, cmdID: "c1", summary: "Type bloomberg.com and press Return", countdown: 60))
        }
    }

    @Test func aQuestionStaysUpThroughEverythingThatCanArriveMeanwhile() {
        let r = Rig()
        r.ask()
        r.hear(EventType.taskUpdated, TaskUpdated(taskID: "t1", state: "active", title: "Go to bloomberg.com"))
        r.hear(EventType.clockReport, ClockReport(cmd_id: "c1"))
        r.label("Waiting for you")
        for phase: BuddyState in [.listening, .thinking, .idle] { r.model.set(state: phase) }  // the microphone
        r.model.setLabel("Listening")
        r.model.showError("Microphone problem")
        r.model.advance(pointer: CGPoint(x: 300, y: 300))  // a moved mouse
        #expect(r.model.confirm?.id == "q1" && r.model.state == .waiting)
        #expect(r.replies.isEmpty, "nothing answered for him")
    }

    @Test func yesNoEscapeStopAndTheCountdownEachAnswerOnce() {
        let r = Rig()
        r.ask("a"); r.model.answerConfirm(true); r.model.answerConfirm(false)
        r.ask("b"); r.model.answerConfirm(false)
        r.ask("c"); r.s.userInput(.interrupt, escape: true); r.s.userInput(.interrupt, escape: true)
        r.ask("d"); r.s.userStop()
        r.ask("e"); r.model.advance(pointer: .zero, now: BuddyModel.now + 61)
        #expect(r.replies == ["a true", "b false", "c false", "d false", "e false"])
        #expect(r.model.confirm == nil)
    }

    @Test func whenTheEngineMovesOnTheQuestionGoesAwayWithoutAnAnswer() {
        let r = Rig()
        r.ask()
        r.label("Working")  // its own time-out, or its own stop
        #expect(r.model.confirm == nil && r.model.state == .working)
        r.ask("q2")
        r.s.close()  // the connection is lost
        #expect(r.model.confirm == nil && r.replies.isEmpty)
    }
}
