import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// A nudge pauses a task: the Mac stops the step but still takes commands, and keeps hearing him until the task ends.
@Suite(.serialized) struct YieldingTests {
    static let press = WireCommand(cmdID: "c", line: "press a", frameSeq: nil, mode: "dry-run")

    static func label(_ s: ClientSession, _ text: String) {
        s.handle(Envelope(type: EventType.labelUpdated, ts: 0, data: .object(["label": .string(text)])))
    }

    static func commands(_ s: ClientSession) {
        let cmd: JSONValue = .object(["cmd_id": .string("d"), "line": .string("press b"), "mode": .string("dry-run")])
        s.handle(Envelope(type: EventType.commands, ts: 0, data: .object(["cmds": .array([cmd]), "frame_seq": .number(1)])))
    }

    @Test func aNudgeEndsTheStepButHisInputKeepsCountingUntilTheTaskEnds() {
        let s = ClientSession(config: SessionConfig())
        s.queue = [Self.press]
        s.userInput(.interrupt, motion: true)
        #expect(s.queue.isEmpty && !s.busy && !s.stopped, "the step ended; nothing is stopped for good")
        #expect(s.backend(for: Self.press) != nil, "commands are taken again")
        Self.label(s, Yielding.label)
        Self.label(s, "Thinking")  // goes on: Claude's first turn takes seconds, and what he does in them still counts
        #expect(s.yielding.holds(at: s.clock.now()))
        Self.label(s, "Listening")
        #expect(!s.yielding.on, "only the end of the task ends the listening")
    }

    @Test func onlyMovementAloneForAboutASecondIsABumpAndAnythingElseIsHimTakingOver() {
        let y = Yielding()
        #expect(y.input(at: 10.0, motion: true) == .bump)
        #expect(y.input(at: 10.1, motion: true) == nil, "reported at most every quarter second")
        #expect(y.input(at: 10.4, motion: true) == .bump)
        #expect(y.input(at: 10.5, motion: false) == .userInput, "a click in the same second as a bump is still a take-over")
        #expect(y.input(at: 10.9, motion: true) == nil, "he took over: nothing more to tell")
        y.goOn()
        #expect(y.input(at: 20.0, motion: true) == .bump)
        for t in stride(from: 20.3, through: 21.0, by: 0.3) { _ = y.input(at: t, motion: true) }
        #expect(y.input(at: 21.3, motion: true) == .userInput, "movement that goes on longer than a second is a take-over")
        y.goOn()
        #expect(y.input(at: 30.0, motion: true) == .bump)
        #expect(y.input(at: 30.8, motion: true) == .bump, "a stop in the movement starts it afresh")
        #expect(y.input(at: 32.0, motion: true) == .bump)
    }

    @Test func oneEscapeEndsTheTaskAtOnceAlsoDuringAPause() {
        let s = ClientSession(config: SessionConfig())
        s.queue = [Self.press]
        s.userInput(.interrupt, escape: true)
        #expect(s.queue.isEmpty && !s.busy && !s.yielding.on, "one Esc is a stop, never a pause that goes on by itself")
        s.userInput(.interrupt)
        Self.label(s, Yielding.waits)
        #expect(s.yielding.on)
        s.userInput(.interrupt, escape: true)
        #expect(!s.yielding.on, "Esc while paused ends it too")
    }

    @Test func commandsOnTheirWayWhenHeTouchedTheMacAreDroppedUntilTheBrainSaysItPaused() {
        let s = ClientSession(config: SessionConfig())
        s.userInput(.interrupt)
        Self.commands(s)
        #expect(s.queue.isEmpty && !s.busy, "stale: he touched the Mac after they were sent")
        Self.label(s, Yielding.label)
        Self.commands(s)
        #expect(!s.queue.isEmpty || s.busy, "once the brain says it paused, what it sends next is new")
    }
}
