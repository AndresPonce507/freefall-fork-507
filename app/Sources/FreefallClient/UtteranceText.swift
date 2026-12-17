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
    /// Short commands that only look, move or open and are plainly whole: they keep the short wait. Never one that sends, types, pastes,
    /// selects, closes, clicks or presses a Return (tests/test_stops.py keeps each one answered by the engine alone and harmless).
    static let plain: Set<String> = [
        "scroll down", "scroll up", "next tab", "previous tab", "new tab", "go back", "go forward", "play", "pause",
        "reload", "refresh", "reload the page", "refresh the page", "full screen", "take a screenshot", "show desktop",
        "volume up", "volume down", "louder", "quieter", "mute", "unmute", "next song", "skip", "sube el volumen", "baja el volumen", "silencia",
        "baja", "sube", "baja un poco", "sube un poco", "siguiente pestana", "pestana siguiente", "pestana anterior", "nueva pestana",
        "recarga la pagina", "regresa", "pantalla completa", "acercate", "alejate",
        "page down", "page up", "pagina abajo", "pagina arriba", "go to the top of the page", "go to the bottom of the page", "top of the page",
        "bottom of the page", "scroll to the top", "scroll to the bottom", "go to the last tab", "ultima pestana", "go to the next tab", "go to the previous tab",
        "bookmark this page", "bookmark this tab", "bookmark the page", "marca la pagina", "atras", "ve atras", "avanza", "refresca", "actualiza la pagina",
        "pestana nueva", "open a new tab", "open new tab", "pausa", "pausar", "reproduce", "siguiente cancion", "cancion anterior", "previous song",
        "show the desktop", "show my desktop", "muestra el escritorio", "screenshot", "captura de pantalla", "toma una captura",
    ]
    /// Everyday sites said whole after "open", "go to", "ve a" or "abre" (`instant.SITES` less a name another one continues, like "google"), and the
    /// nth tab (8 English, then 8 Spanish ordinals): a test builds both the way `built` does and keeps them in step with the engine.
    static let plainSites = "gmail,youtube,google docs,google drive,google sheets,google slides,google calendar,google maps,google translate,bloomberg,cnn,bbc,espn,reuters,npr,new york times,washington post,wall street journal,guardian,whatsapp web,slack web,facebook,instagram,linkedin,github,netflix,amazon,wikipedia,reddit"
    static let plainTabs = "first second third fourth fifth sixth seventh eighth primera segunda tercera cuarta quinta sexta septima octava"
    private static let built: Set<String> = {
        let sites = plainSites.split(separator: ",").map(String.init), nth = plainTabs.split(separator: " ").map(String.init)
        let english = ["open the", "go to the", "switch to the"].flatMap { v in nth.prefix(8).map { "\(v) \($0) tab" } }
        let spanish = ["abre la", "ve a la"].flatMap { v in nth.suffix(8).map { "\(v) \($0) pestana" } }
        return Set(english + spanish + ["open", "go to", "ve a", "abre"].flatMap { v in sites.map { "\(v) \($0)" } })
    }()
    /// "open the calendar", "abre el correo": one name after an article. A kind of thing ("open the file", "abre la segunda") has more to come.
    static let kinds = Set(
        """
        file files folder app application window tab page document item thing one new last next previous first second third fourth fifth other \
        another same top bottom archivo carpeta aplicacion ventana pestana pagina documento cosa uno una nuevo nueva ultimo ultima siguiente \
        anterior primero primera segundo segunda otro otra
        """.split(whereSeparator: \.isWhitespace).map(String.init))
    /// The same phrases the engine takes as a stop (`listen.STOP`, a test holds them equal; no accents, "don't" as spoken): alone, they end at once.
    public static let stops: Set<String> = [
        "stop", "cancel", "wait", "never mind", "nevermind", "hold on", "hang on", "no", "para", "cancela", "espera", "alto", "basta", "detente",
        "dejalo", "parate", "esperate", "enough", "that's enough", "forget it", "not that", "hold it", "stop it", "stop doing that", "wait a second",
        "wait a minute", "wait a moment", "don't send", "don't send it", "no lo mandes", "no lo envies", "ya basta", "ya para", "cancela eso", "para eso",
        "un momento", "espera un momento", "espera un segundo", "don't do that", "no lo hagas", "no sigas", "olvidalo",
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
        if Self.plain.contains(line) || Self.built.contains(line) || (Self.opensOne(words) && !open) { return Self.shortWait }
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

    private static func opensOne(_ words: [String]) -> Bool {
        guard words[0] == "open" || words[0] == "abre", !kinds.contains(words[words.count - 1]) else { return false }
        return words.count == 2 || (words.count == 3 && ["the", "my", "el", "la", "mi"].contains(words[1]))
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
