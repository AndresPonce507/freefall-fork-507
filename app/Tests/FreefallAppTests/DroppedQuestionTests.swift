import FreefallClient
import Testing
@testable import FreefallApp
@testable import FreefallClient

/// The connection drops (the dying engine's socket closes before the restart) with a question up and the mic closed: he is told once, and it is never answered for him.
@MainActor @Test func aDroppedConnectionWithAQuestionUpAndTheMicClosedTellsHimOnce() {
    let app = AppState()
    app.status = .connected
    app.label = .waiting
    app.overlay.model.requestConfirm(id: "c1", summary: "Delete the file", countdown: 60)
    var answered = false
    app.overlay.model.onConfirm = { _, _ in answered = true }
    app.status = .unreachable("The connection closed")  // what AppState's disconnected handler does, in order
    app.engineLost()
    #expect(!answered, "the question was answered for him")
    #expect(app.overlay.model.confirm == nil)
    #expect(app.talkError == Talk.engineLost, "the question vanished without a word")
    app.talkError = nil
    app.label = .working
    app.engineLost()  // the restart arrives too
    #expect(app.talkError == nil, "he was told twice")
}

/// Same with a task running and no question.
@MainActor @Test func aDroppedConnectionWithATaskRunningAndTheMicClosedTellsHim() {
    let app = AppState()
    app.status = .unreachable("The connection closed")
    app.label = .working
    app.engineLost()
    #expect(app.talkError == Talk.engineLost, "the task vanished without a word")
}
