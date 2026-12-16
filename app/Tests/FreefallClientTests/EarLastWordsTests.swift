import Foundation
import Testing
@testable import FreefallClient

@available(macOS 26.0, *)
final class FakeRecognizer: Recognizing, @unchecked Sendable {
    var onFinish: () async -> Void = {}
    func feed(_ pcm: Data) {}
    func finish() async { await onFinish() }
    func finalize(through time: Double) {}
    func cancel() {}
}

/// The quiet end of his last words (0.7 s) falls inside the recogniser's finishing (0.78 s): the words are still given, once, as final.
@available(macOS 26.0, *)
@Test func theLastWordsBeforeTheSecondPressAreNotLostToTheQuietTimer() async throws {
    let fake = FakeRecognizer()
    var result: ((Recognizing, Words, Bool) -> Void)?
    let ear = AppleEar(locale: Locale(identifier: "en_US")) { _, _, onResult, _ in result = onResult; return fake }
    var finals: [String] = []
    ear.onText = { text, final in if final { finals.append(text) } }
    try await ear.start(hints: [])
    result?(fake, [("scroll", 0, 0.5, nil)], false)
    fake.onFinish = { result?(fake, [("scroll down", 0, 0.5, nil)], false); try? await Task.sleep(nanoseconds: 780_000_000) }
    await ear.finish()
    ear.stop()  // as Talk does the moment finish returns
    try await Task.sleep(nanoseconds: 300_000_000)
    #expect(finals == ["scroll down"])
}
