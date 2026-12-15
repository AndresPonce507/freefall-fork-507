import Foundation
import FreefallCore
import FreefallClient
import Testing
@testable import FreefallApp
@testable import FreefallClient

private func activeTask(_ app: AppState) {
    app.tasks = []
    app.brainSession = "s_1"
    app.status = .connected
    app.taskUpdated(TaskUpdated(taskID: "t1", state: "active", title: "open notes"))
}

@MainActor @Test func aTaskRowDoesNotStayActiveAfterTheEngineIsLost() {
    let app = AppState()
    activeTask(app)
    app.status = .unreachable("The connection closed")  // the disconnected handler, in order
    app.engineLost()
    app.failPending("The connection closed")
    #expect(app.current == nil, "the popover still shows the dead task as running")
    #expect(app.tasks.first?.state == "stopped" && app.tasks.first?.ended != nil)
}

@MainActor @Test func whenTheEngineGivesUpThePillDoesNotStayThinkingAndHeIsTold() {
    let app = AppState()
    activeTask(app)
    app.label = .thinking
    app.overlay.model.set(state: .thinking, text: "Thinking")
    app.engineEvent(.gaveUp("Freefall's engine keeps stopping."))
    #expect(app.overlay.model.state != .thinking)
    #expect(app.talkError == AppState.engineGaveUp && app.overlay.model.bubble?.text == AppState.engineGaveUp)
    #expect(app.label == .idle && app.current == nil, "a task row or the label still says something runs")
}

@MainActor @Test func whenTheEngineGivesUpWithAQuestionUpItIsNotAnsweredAndHeIsTold() {
    let app = AppState()
    app.tasks = []
    app.status = .connected
    var cfg = SessionConfig()
    cfg.mode = .dryRun  // nothing is ever posted to the Mac
    cfg.captureEnabled = false
    app.session = ClientSession(config: cfg, overlay: app.overlay)
    app.label = .waiting
    app.overlay.model.requestConfirm(id: "c1", summary: "Delete the file", countdown: 60)
    var answered = false
    app.overlay.model.onConfirm = { _, _ in answered = true }
    app.engineEvent(.gaveUp("Freefall's engine keeps stopping."))
    #expect(!answered, "the question was answered for him")
    #expect(app.overlay.model.confirm == nil && app.talkError == AppState.engineGaveUp)
}

@Test func aRowLeftActiveByTheLastRunIsHealedAtLaunch() {
    let old = TaskRecord(id: "a", run: "s_old/1", title: "open notes", state: "active", started: Date(timeIntervalSince1970: 1), ended: nil, mode: "drive")
    let done = TaskRecord(id: "b", run: "s_old/2", title: "x", state: "done", started: Date(timeIntervalSince1970: 1), ended: Date(timeIntervalSince1970: 2), mode: "drive")
    let healed = TaskBook.healed([old, done], now: Date(timeIntervalSince1970: 9))
    #expect(healed.map(\.state) == ["stopped", "done"] && healed[0].ended == Date(timeIntervalSince1970: 9))
}
