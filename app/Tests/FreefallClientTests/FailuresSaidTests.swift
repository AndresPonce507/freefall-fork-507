import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Failures and long tasks sound, on a fake clock and a fake voice: nothing is played.
@MainActor @Suite(.serialized) struct FailuresSaidTests {
    final class Rig {
        let s = ClientSession(config: SessionConfig(), overlay: OverlayController())
        let voice = FakeSpeech()
        var tones: [Cues.Tone] = []
        var t = 100.0
        init() {
            s.cues.now = { [unowned self] in t }
            s.tones = { [unowned self] in tones.append($0) }
        }
        func hear<T: Encodable>(_ type: String, _ payload: T) { s.handle(Envelope(type: type, ts: 0, data: (try? JSONValue.from(payload)) ?? [:])) }
        func fail(_ code: String, _ message: String) { hear(EventType.error, ErrorEvent(code: code, message: message)) }
        func task(_ state: String) { hear(EventType.taskUpdated, TaskUpdated(taskID: "t1", state: state, title: "Reply")) }
    }

    @Test func aFailureIsSpokenOrGivesOneLowToneAndNeverWhenHeTookOver() {
        let r = Rig()
        r.fail("paused", "Paused"); r.fail("resume", "I could not go on")
        #expect(r.tones.isEmpty)
        r.fail("error", "first")
        r.t += 1; r.fail("error", "second")  // 1 s later: still the same alarm
        #expect(r.tones == [.low])
        r.s.speaker = r.voice; r.t += 5
        r.fail("error", "“Reply to Ana” did not finish: the screen changed while I was working. More words.")
        #expect(r.voice.spoken == ["That did not finish: the screen changed while I was working"] && r.tones == [.low])  // spoken: no tone
    }

    @Test func aTaskThatRanThreeSecondsEndsWithAHighNoteUnlessALineWasSpoken() {
        let r = Rig()
        r.task("active"); r.t += 0.5; r.task("done")
        r.task("active"); r.t += 3; r.task("done")
        #expect(r.tones == [.high])  // 0.5 s stays silent
        r.s.speaker = r.voice
        r.task("active"); r.t += 1; r.hear(EventType.say, SayEvent(text: "Done, I replied")); r.t += 3; r.task("done")
        #expect(r.tones == [.high])  // a spoken line already ended it
    }
}
