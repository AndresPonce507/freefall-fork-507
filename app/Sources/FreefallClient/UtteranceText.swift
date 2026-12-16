import Foundation

/// One utterance as the recogniser tells it: final pieces stay, the newest
/// partial replaces the older one, and quiet ends it. Pure, no clock of its own.
public struct UtteranceText: Equatable, Sendable {
    /// Words that cannot end a sentence: after one of them he is still thinking. English and Spanish, folded to lower case without accents.
    static let openers = Set(
        """
        a an the my to and or then with for from in on at of into called named saying say says tell type write that him her them \
        i need want can could would which where when because if your um uh \
        el la los las un una de del en con para por que y o al mi tu quiero necesito puedes
        """.split(whereSeparator: \.isWhitespace).map(String.init))
    /// Only lead-in words (and openers), or one bare verb: he has not asked for anything yet. "you" counts only here: "can you".
    static let leadIns = Set("you okay ok so hey freefall well oh entonces bueno pues oye".split(separator: " ").map(String.init))
    static let bareVerbs = Set("scroll click open search find show select close press tap send switch".split(separator: " ").map(String.init))
    /// "click that": a bare verb, maybe "on", then a pronoun. It is a whole command, so it ends at the normal wait, not the open one.
    static let deicticVerbs = Set("click open close copy select delete play press tap".split(separator: " ").map(String.init))
    static let pronouns = Set("that him her them".split(separator: " ").map(String.init))
    /// Whole phrases that end in an opener word and are done: they do not wait for more.
    static let whole: Set<String> = [
        "turn it on", "turn on", "switch on", "zoom in", "log in", "sign in", "what is that", "what's that", "read that", "explain that",
    ]
    /// Short commands that are plainly whole: they keep the short wait.
    static let plain: Set<String> = [
        "scroll down", "scroll up", "next tab", "previous tab", "new tab", "close tab", "close this tab", "go back", "go forward", "play", "pause",
        "reload", "refresh", "reload the page", "refresh the page", "full screen", "hit enter", "take a screenshot", "show desktop",
        "volume up", "volume down", "louder", "quieter", "mute", "unmute", "next song", "skip", "sube el volumen", "baja el volumen", "silencia",
        "baja", "sube", "baja un poco", "sube un poco", "siguiente pestana", "pestana siguiente", "pestana anterior", "nueva pestana",
        "cierra la pestana", "recarga la pagina", "vuelve", "regresa", "pantalla completa", "acercate", "alejate", "haz clic",
    ]
    /// The same phrases the engine takes as a stop (`listen.STOP`, a test holds them equal; no accents, "don't" as spoken): alone, they end at once.
    public static let stops: Set<String> = [
        "stop", "cancel", "wait", "never mind", "nevermind", "hold on", "hang on", "no", "para", "cancela", "espera", "alto", "basta", "detente",
        "dejalo", "parate", "esperate", "enough", "that's enough", "forget it", "not that", "hold it", "stop it", "stop doing that", "wait a second",
        "wait a minute", "wait a moment", "don't send", "don't send it", "no lo mandes", "no lo envies", "ya basta", "ya para", "cancela eso", "para eso",
        "un momento", "espera un momento", "espera un segundo", "don't do that", "no lo hagas", "no sigas",
    ]
    /// His whole utterance is a stop phrase.
    public static func isStop(_ text: String) -> Bool { stops.contains(words(text).joined(separator: " ")) }
    static let stopWait: TimeInterval = 0.5
    static let shortWait: TimeInterval = 0.7
    static let normalWait: TimeInterval = 1.1
    /// An unfinished thought: about 3 s for the next word.
    static let openWait: TimeInterval = 3.0
    private var finals: [String] = []
    private var partial = ""
    private var lastWord: TimeInterval = 0

    public init() {}

    /// The whole utterance so far.
    public var text: String {
        (finals + [partial]).filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// How long without a new word ends the utterance: a stop word alone, 0.5 s; a short plain command, 0.7 s;
    /// an unfinished thought, 3 s; anything else, 1.1 s.
    public var quiet: TimeInterval {
        let words = Self.words(text)
        let line = words.joined(separator: " ")
        if words.isEmpty { return Self.shortWait }
        if Self.stops.contains(line) { return Self.stopWait }
        if Self.isDeictic(words) { return Self.normalWait }
        let open = Self.endsOpen(words) && !Self.whole.contains(line)
        if Self.plain.contains(line) || (words.count == 2 && (words[0] == "open" || words[0] == "abre") && !open) { return Self.shortWait }
        let lead = words.allSatisfy { Self.leadIns.contains($0) || Self.openers.contains($0) }
        return open || lead || Self.bareVerbs.contains(line) ? Self.openWait : Self.normalWait
    }

    /// Lower case, no accents or punctuation, and a trailing "please" or "por favor" left off.
    public static func words(_ text: String) -> [String] {
        var words = text.lowercased().folding(options: .diacriticInsensitive, locale: nil).replacingOccurrences(of: "\u{2019}", with: "'")
            .split(separator: " ").map { $0.trimmingCharacters(in: .punctuationCharacters) }.filter { !$0.isEmpty }
        if words.last == "please" { words.removeLast() } else if words.suffix(2) == ["por", "favor"] { words.removeLast(2) }
        return words
    }

    private static func isDeictic(_ words: [String]) -> Bool {
        guard (2...3).contains(words.count), deicticVerbs.contains(words[0]), pronouns.contains(words[words.count - 1]) else { return false }
        return words.count == 2 || ["on", "in", "at"].contains(words[1])
    }

    /// The last word needs another. "para" is Spanish "for" only after at least two other words; alone it is a stop.
    private static func endsOpen(_ words: [String]) -> Bool {
        guard let last = words.last, openers.contains(last) else { return false }
        return last != "para" || words.count >= 3
    }

    /// `audioMoved`: how far the recogniser's last word end moved with this piece. A revision of the same words (a final's
    /// capital or full stop) restarts the quiet clock only if audio moved by 40 ms or the word count changed. Says whether it did.
    @discardableResult
    public mutating func hear(_ piece: String, final: Bool, at now: TimeInterval, audioMoved: TimeInterval = 1) -> Bool {
        let before = text
        let piece = piece.trimmingCharacters(in: .whitespacesAndNewlines)
        if final {
            if !piece.isEmpty { finals.append(piece) }
            partial = ""
        } else {
            partial = piece
        }
        let adds = audioMoved >= 0.04 || text.split(separator: " ").count != before.split(separator: " ").count
        if text != before && adds { lastWord = now }
        return adds
    }

    /// Seconds still to wait for the quiet to end the utterance.
    public func wait(at now: TimeInterval) -> TimeInterval { max(0, lastWord + quiet - now) }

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
