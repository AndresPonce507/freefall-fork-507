import Testing
@testable import FreefallClient
@testable import FreefallCore

/// With no dictation, nothing can hear him; the brain says so and the app shows the sentence whole.
@MainActor @Suite(.serialized) struct DictationDeniedTests {
    @Test func dictation_denied_shows_plain_sentence() {
        let sentence = "Freefall can't hear you. Turn on Dictation and allow Speech Recognition for Freefall in System Settings."
        let s = ClientSession(config: SessionConfig(), overlay: OverlayController())
        s.handle(Envelope(type: EventType.error, ts: 0, data: ["code": .string("audio_removed"), "message": .string(sentence)]))
        #expect(s.overlay?.model.bubble?.text == sentence)  // not cut to the 40 letters of the pill
    }
}
