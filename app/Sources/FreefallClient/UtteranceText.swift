import Foundation

/// One utterance as the recogniser tells it: final pieces stay, the newest
/// partial replaces the older one, and quiet ends it. Pure, no clock of its own.
public struct UtteranceText: Equatable, Sendable {
    /// Words that cannot end a sentence: after one of them he is still thinking.
    static let openers = Set(
        "a an the my to and or then with for from in on at of into called named saying say says tell type write that him her them".split(separator: " ").map(String.init))
    private var finals: [String] = []
    private var partial = ""
    private var lastWord: TimeInterval = 0

    public init() {}

    /// The whole utterance so far.
    public var text: String {
        (finals + [partial]).filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// How long without a new word ends the utterance: 1.5 s after an opener, else 0.7 s.
    public var quiet: TimeInterval {
        let last = text.split(separator: " ").last.map { $0.lowercased().trimmingCharacters(in: .punctuationCharacters) }
        return last.map(Self.openers.contains) == true ? 1.5 : 0.7
    }

    public mutating func hear(_ piece: String, final: Bool, at now: TimeInterval) {
        let before = text
        let piece = piece.trimmingCharacters(in: .whitespacesAndNewlines)
        if final {
            if !piece.isEmpty { finals.append(piece) }
            partial = ""
        } else {
            partial = piece
        }
        if text != before { lastWord = now }
    }

    /// The finished text once `quiet` has passed without a new word; starts the next utterance.
    public mutating func endIfQuiet(at now: TimeInterval) -> String? {
        now - lastWord >= quiet ? finish() : nil
    }

    /// End now. Nil when nothing was said.
    public mutating func finish() -> String? {
        defer { finals = []; partial = "" }
        let done = text
        return done.isEmpty ? nil : done
    }
}
