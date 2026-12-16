import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

@MainActor @Suite(.serialized) struct CountdownTests {
    final class Voice: SpeechEngine {  // `speaking` true: the microphone drops his words
        let name = "test"
        var (spoken, speaking) = ([String](), false)
        func speak(_ text: String) { spoken.append(text) }
        func stop() { speaking = false }
    }

    final class Rig {
        let s = ClientSession(config: SessionConfig(), overlay: OverlayController())
        let voice = Voice()
        var replies: [String] = [], t = BuddyModel.now
        var m: BuddyModel { s.overlay!.model }
        init(sees: Bool = true) {
            s.speaker = voice
            m.onConfirm = { [unowned self] id, ok in replies.append("\(id) \(ok)") }
            m.screenReady = { _ in sees }
            m.topSpot = TopSpot(display: 1, y: 6)
        }
        func ask(_ id: String, auto: Bool = true, countdown: Double = 4, lay: Bool = true) {
            let q = ConfirmRequest(confirmID: id, cmdID: "c", summary: "press return (send)", countdown: countdown, auto: auto)
            s.handle(Envelope(type: EventType.confirmRequest, ts: 0, data: (try? JSONValue.from(q)) ?? [:]))
            m.sessionLive = { true }  // the test has no socket
            t = max(t, m.confirm?.start ?? 0)
            let r = CGRect(x: 600, y: 6, width: 220, height: 34)
            if lay, m.pillRect != r { m.pillRect = r }  // the view reports where it drew, only when that changed
        }
        func run(_ seconds: Double) {
            for _ in 0..<Int((seconds * 60).rounded()) { t += 1.0 / 60; m.advance(pointer: .zero, now: t) }
        }
    }

    @Test func aCountdownThatRunsOutGoesAhead() {
        let r = Rig()
        r.ask("a")
        r.run(3.9); let early = r.replies; r.run(0.2)
        #expect(early.isEmpty && r.replies == ["a true"] && r.m.confirm == nil && r.voice.spoken == ["Sending in 4."])  // no stop word
    }

    @Test func aWaitingQuestionThatRunsOutMeansNo() {
        let r = Rig()
        r.ask("w", auto: false, countdown: 3)
        r.run(3.5)
        #expect(r.replies == ["w false"] && r.voice.spoken.count == 1)  // said once, and no answer means No
        r.ask("z", countdown: 0)  // auto with no time is not a countdown
        r.run(1.5)
        #expect(r.replies == ["w false", "z false"])
    }

    @Test func aCountdownHeCannotSeeOrHearNeverGoesAhead() {
        func trial(sees: Bool = true, drawn: Bool = true, before: Double = 0, after: Double = 5, _ change: (Rig) -> Void = { _ in }) -> Rig {
            let r = Rig(sees: sees)
            r.ask("a", lay: drawn)
            r.run(before)
            change(r)
            r.run(after)
            return r
        }
        #expect([trial(drawn: false), trial(sees: false)].map(\.replies) == [["a false"], ["a false"]])  // never drawn; locked, asleep or hidden
        #expect(trial(sees: false).voice.spoken.count == 2)  // and it tells him aloud
        #expect(trial(before: 3) { $0.m.screenReady = { _ in false } }.replies == ["a false"])  // the Mac sleeps at second 3
        #expect(trial(before: 1, after: 4) { $0.m.sessionLive = { false } }.replies == ["a false"])
        #expect(trial(after: 0) { $0.m.advance(pointer: .zero, now: $0.t + 3600) }.replies.isEmpty)  // a clock jump adds no seen time
        #expect(trial(after: 4.2) { $0.voice.speaking = true }.replies.isEmpty)  // Freefall is talking: the microphone drops his "stop"
    }

    @Test func aLostEngineEscOrStopEndsACountdownAsNo() {
        let lost = Rig()
        lost.ask("a")
        lost.run(1)
        lost.m.dropConfirm()  // nothing is sent, and nothing goes ahead later
        lost.run(5)
        #expect(lost.replies.isEmpty && lost.m.confirm == nil)
        let stop = Rig()
        stop.ask("a")
        stop.ask("b")
        stop.m.tapConfirm(true)  // a countdown has no Yes
        stop.m.tapConfirm(false)  // Stop works at once
        stop.m.declineAll()
        let esc = Rig()
        esc.ask("a")
        var arbiter = InputArbiter()
        esc.s.userInput(arbiter.observe(ObservedInput(kind: .keyDown, keyCode: Keys.escapeKeyCode, time: 1), agentBusy: esc.s.busy), escape: true)
        esc.s.escapePressed()  // the input tap's onEscape, on every Esc: one is enough
        esc.run(4.2)
        #expect(stop.replies == ["a false", "b false"] && esc.replies == ["a false"])
    }

    @Test func aPillThatMovesScreensKeepsItsCountdown() {
        let r = Rig()
        r.ask("a")
        r.run(3)
        r.m.placeTop(pointer: CGPoint(x: 1500, y: 100), screens: [TopScreen(id: 2, frame: .infinite, menuBar: 24, notch: 0)])
        r.m.pillReported(CGRect(x: 1700, y: 6, width: 220, height: 34), on: 2)
        r.m.pillReported(nil, on: 1)  // the old screen's empty report lands last
        r.run(3.9)  // its four seconds start again, and Stop stays clickable
        #expect(r.replies.isEmpty && r.m.pillRect != nil)
        r.run(0.3)
        #expect(r.replies == ["a true"])
    }

    @Test func queuedCountdownsEachGetTheirFullTime() {
        let r = Rig()
        for (id, auto) in [("w", false), ("a", true), ("b", true)] { r.ask(id, auto: auto, countdown: auto ? 4 : 60) }
        r.run(5)  // the question is still up and the countdowns wait behind it
        r.m.tapConfirm(false, at: r.m.confirm!.start + 1)
        r.run(4.2)  // the next pill has the same width, so the view reports nothing new
        #expect(r.replies == ["w false", "a true"])
        r.run(3.5); let early = r.replies.count; r.run(0.5)
        #expect(early == 2 && r.replies == ["w false", "a true", "b true"])
    }
}
