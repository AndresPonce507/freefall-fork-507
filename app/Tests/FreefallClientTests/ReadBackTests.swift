import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// "Read it back" on a fake Mac and a fake voice: nothing is spoken aloud and no field is read.
@MainActor @Suite(.serialized) struct ReadBackTests {
    final class Rig {
        let s: ClientSession
        let voice = FakeSpeech()
        let mine = NSObject()
        lazy var field = ReadBack.Field(text: "Hi Ana. I will come on Friday. Bring the keys.", id: mine)
        var reads = 0
        var t = 0.0
        init(_ mode: InputMode = .background) {
            var config = SessionConfig()
            config.mode = mode
            s = ClientSession(config: config, overlay: OverlayController())
            s.speaker = voice
            s.front.passwordApps = ["1password"]
            s.front.systemFront = { FrontContext.App(pid: 300, name: "Mail") }
            s.front.readTitle = { _ in "New Message" }
            s.readBack.field = { [unowned self] _ in reads += 1; return field }
            s.readBack.now = { [unowned self] in t }
        }
    }

    @Test func theWholeDraftIsSpokenHereAndOnlyItsLengthIsReported() {
        let r = Rig()
        let out = r.s.readBackDraft()
        #expect(r.voice.spoken == ["To New Message:", "Hi Ana. I will come on Friday. Bring the keys."])
        #expect(out.ok && out.observed == ["read": "46 characters"])
        r.field.text = String(repeating: "word ", count: 600)  // 3000 characters: cut between words
        _ = r.s.readBackDraft()
        #expect(r.voice.spoken.last?.hasSuffix(". And 200 more words.") == true)
    }

    @Test func aSecureFieldOrAPasswordAppIsNeverRead() {
        let r = Rig()
        r.field = ReadBack.Field(text: nil, secure: true)
        let secure = r.s.readBackDraft()
        r.s.front.systemFront = { FrontContext.App(pid: 301, name: "1Password") }
        r.field = ReadBack.Field(text: "hunter2")
        let before = r.reads
        let app = r.s.readBackDraft()
        #expect(!secure.ok && secure.error?.hasPrefix("readback_refused") == true)
        #expect(!app.ok && app.error?.hasPrefix("readback_refused") == true && r.reads == before && r.voice.spoken.isEmpty)
    }

    @Test func aSpanishLineGetsASpanishVoiceAndAnEnglishOneKeepsTheDefault() {
        let voices = [Speech.VoiceInfo(id: "en", language: "en-US", quality: 3), Speech.VoiceInfo(id: "es-ES", language: "es-ES", quality: 3),
                      Speech.VoiceInfo(id: "es-MX", language: "es-MX", quality: 2), Speech.VoiceInfo(id: "es-CO", language: "es-CO", quality: 1)]
        func pick(_ line: String, _ from: [Speech.VoiceInfo]? = nil) -> String? { Speech.voiceID(for: line, system: "en-US", installed: from ?? voices) }
        #expect(pick("Hola Ana, mañana te mando el informe completo por correo.") == "es-CO")  // his region before a premium Spain voice
        #expect(pick("Hola Ana, mañana te mando el informe completo por correo.", Array(voices.dropLast())) == "es-MX")
        #expect(pick("Hi Ana, I will send you the whole report tomorrow by email.") == nil && pick("Hola Ana") == nil)
    }

    @Test func afterAnEditOnlyTheChangedSentenceIsSpoken() {
        let r = Rig()
        r.s.readBackEdit()
        #expect(r.voice.spoken.isEmpty)  // nothing was read back first
        _ = r.s.readBackDraft()
        r.field.text = "Hi Ana. I will come on Saturday. Bring the keys."
        r.s.readBackEdit()
        #expect(r.voice.spoken.last == "I will come on Saturday.")
        r.t = 301
        r.field.text = "Hi Ana. I will come on Sunday. Bring the keys."
        let count = r.voice.spoken.count
        r.s.readBackEdit()
        #expect(r.voice.spoken.count == count)  // five minutes passed
    }

    @Test func anotherFieldInTheSameAppIsNeverReadAndAFullRewriteOnlyGetsANotice() {
        let r = Rig()
        _ = r.s.readBackDraft()
        r.field = ReadBack.Field(text: "Card 4111 1111 1111 1111. Expires 12/29.", id: NSObject())
        r.s.readBackEdit()
        #expect(r.voice.spoken.count == 2)  // only the read-back itself
        r.field = ReadBack.Field(text: "Totally new. Every line. Is different.", id: r.mine)
        r.s.readBackEdit()
        #expect(r.voice.spoken.last == ReadBack.rewritten && !r.voice.spoken.joined().contains("Totally"))
        let said = r.voice.spoken.count
        r.field = ReadBack.Field(text: "\n", id: r.mine)  // sent: the box is empty
        r.s.readBackEdit()
        #expect(r.voice.spoken.count == said)
    }

    @Test func theFieldIsReadOnlyWhenARequestEndsAfterAReadBackAndNeverAfterFiveMinutes() {
        let r = Rig()
        r.s.readBackEdit()
        #expect(r.reads == 0)  // nothing was read back: no field is touched
        _ = r.s.readBackDraft()
        r.t = 301
        let before = r.reads
        r.s.readBackEdit()
        r.t = 10  // even a clock gone back finds the draft forgotten
        #expect(!r.s.readBack.armed(pid: 300) && r.reads == before)
    }

    @Test func theReadbackLineIsReadHereAndGuideRefusesIt() async throws {
        for (mode, spoken) in [(InputMode.background, 2), (.guide, 0)] {
            let r = Rig(mode)
            var out: ExecOutcome?
            r.s.events.commandDone = { out = $1 }
            r.s.queue = [WireCommand(cmdID: "a", line: "readback", frameSeq: nil, mode: mode.rawValue)]
            r.s.pump()
            try await Task.sleep(nanoseconds: 50_000_000)  // the executor's answer comes back on main
            #expect(out?.ok == (spoken > 0) && r.voice.spoken.count == spoken)
            #expect(out?.observed["read"] == (spoken > 0 ? "46 characters" : nil))
        }
    }
}
