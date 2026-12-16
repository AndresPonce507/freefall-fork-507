import Testing
@testable import FreefallClient
@testable import FreefallCore

@Suite(.serialized) struct TakeOverTests {
    private func drive(overlay: OverlayController? = nil, mode: InputMode = .drive) -> ClientSession {
        var cfg = SessionConfig()
        cfg.mode = mode
        let s = ClientSession(config: cfg, overlay: overlay)
        let live = TaskUpdated(taskID: "1", state: "active", title: "t")
        s.handle(Envelope(type: EventType.taskUpdated, ts: 0, data: (try? JSONValue.from(live)) ?? [:]))
        return s
    }

    @Test func aClickWhileClaudeThinksPausesTheTask() {
        let s = drive()
        var arbiter = InputArbiter()
        let d = arbiter.observe(ObservedInput(kind: .mouseDown, time: 1, x: 5, y: 5), agentBusy: s.agentBusy)
        s.userInput(d)
        #expect(d == .interrupt && s.yielding.touched, "the brain is told, and a step already on its way is dropped")
    }

    @Test func oneEscapeEndsTheTaskWhileClaudeThinks() {
        let s = drive()
        var halts = 0
        s.events.halted = { halts += 1 }
        var arbiter = InputArbiter()
        let d = arbiter.observe(ObservedInput(kind: .keyDown, keyCode: Keys.escapeKeyCode, time: 1), agentBusy: s.agentBusy)
        s.userInput(d, escape: true)
        #expect(d == .interrupt && halts == 1 && !s.agentBusy)
    }

    @MainActor @Test func aClickThatAnswersHisQuestionIsNotATakeOver() {
        let s = drive(overlay: OverlayController())
        let q = ConfirmRequest(confirmID: "a", cmdID: "c", summary: "press return (send)", countdown: 0, auto: false)
        s.handle(Envelope(type: EventType.confirmRequest, ts: 0, data: (try? JSONValue.from(q)) ?? [:]))
        #expect(s.overlay?.model.confirm != nil && !s.agentBusy)
    }

    @Test func aDryRunClickWhileClaudeThinksIsIgnored() {
        let s = drive(mode: .dryRun)
        var arbiter = InputArbiter()
        let d = arbiter.observe(ObservedInput(kind: .mouseDown, time: 1, x: 5, y: 5), agentBusy: s.agentBusy)
        s.userInput(d)
        #expect(d != .interrupt && !s.yielding.touched)
    }
}
