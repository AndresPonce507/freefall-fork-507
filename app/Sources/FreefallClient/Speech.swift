import AVFoundation
import Foundation
import NaturalLanguage

/// Spoken replies: every `say` line is spoken as it arrives.
///
/// The engine is the on-device voice (AVSpeechSynthesizer): no key, no network.
/// `stop()` silences it at once (talk shortcut, Esc).
public protocol SpeechEngine: AnyObject {
    var name: String { get }
    /// Queue one line; lines play in order.
    func speak(_ text: String)
    /// Stop now and drop everything queued.
    func stop()
    /// A line is being spoken or waits to be. The microphone hears meanwhile, but only a stop word gets through (`Speech.stopOver`).
    var speaking: Bool { get }
    /// The lines spoken or waiting, as one text: what the microphone's echo is made of.
    var spokenLine: String { get }
}

extension SpeechEngine {
    public var speaking: Bool { false }
    public var spokenLine: String { "" }
}

/// What the user picked in Settings > Voice.
public struct SpeechSettings: Equatable, Sendable {
    public var enabled = true
    /// An AVSpeechSynthesisVoice identifier (nil = the system voice for the user's language).
    public var voice: String?
    /// 0...1, 0.5 is normal speed.
    public var rate: Double = 0.5

    public init(enabled: Bool = true, voice: String? = nil, rate: Double = 0.5) {
        self.enabled = enabled
        self.voice = voice
        self.rate = rate
    }
}

/// The lines spoken or waiting, and those that ended a moment ago: the ear hears a line's echo up to about a second late.
struct SpokenLines {
    static let echoSeconds = 1.5
    private var lines: [(key: ObjectIdentifier, text: String, ended: TimeInterval?)] = []

    mutating func add(_ text: String, _ key: ObjectIdentifier, at now: TimeInterval) {
        lines.removeAll { $0.ended.map { now - $0 >= Self.echoSeconds } ?? false }
        lines.append((key, text, nil))
    }

    /// `key`'s line ended; with no key, every line did.
    mutating func end(_ key: ObjectIdentifier? = nil, at now: TimeInterval) {
        for i in lines.indices where lines[i].ended == nil && (key == nil || lines[i].key == key) { lines[i].ended = now }
    }

    func text(at now: TimeInterval) -> String {
        lines.filter { $0.ended.map { now - $0 < Self.echoSeconds } ?? true }.map(\.text).joined(separator: " ")
    }
}

public enum Speech {
    /// His stop phrase at the end of what the ear `heard` while Freefall spoke `line`, or nil. A phrase that is also in
    /// `line` may be Freefall's own voice coming back in, so it never counts; nor does a last word that is only the
    /// start of a word of `line` (the recogniser's early guesses: "no" of "Notes").
    public static func stopOver(_ heard: String, voice line: String) -> String? {
        let h = UtteranceText.words(heard), l = UtteranceText.words(line)
        for k in stride(from: min(h.count, 4), through: 1, by: -1) {
            let tail = Array(h.suffix(k))
            let phrase = tail.joined(separator: " ")
            let echoed = (0...max(0, l.count - k)).contains { i in
                let seg = Array(l[i..<min(l.count, i + k)])
                return seg.count == k && seg.dropLast() == tail.dropLast() && seg[k - 1].hasPrefix(tail[k - 1])
            }
            if UtteranceText.stops.contains(phrase), !echoed { return phrase }
        }
        return nil
    }

    /// An installed voice, as far as picking one needs: `quality` is AVSpeechSynthesisVoiceQuality's raw value (1 default, 2 enhanced, 3 premium).
    struct VoiceInfo: Equatable {
        var id: String
        var language: String
        var quality: Int
    }

    static let regions = ["es": ["es-CO", "es-MX"]]

    /// The language of a line of at least three words, or nil when the recogniser is under 60% sure (short lines guess wrong).
    static func language(of line: String) -> String? {
        guard line.split(whereSeparator: \.isWhitespace).count >= 3 else { return nil }
        let r = NLLanguageRecognizer()
        r.processString(line)
        guard let (lang, p) = r.languageHypotheses(withMaximum: 1).first, p >= 0.6 else { return nil }
        return String(lang.rawValue.prefix(2))
    }

    /// The installed voice for a line that is not in the system's language: his preferred region first, then the best quality. Nil keeps the default voice.
    static func voiceID(for line: String, system: String, installed: [VoiceInfo]) -> String? {
        guard let lang = language(of: line), lang != system.prefix(2) else { return nil }
        let rank = { (v: VoiceInfo) in regions[lang]?.firstIndex(of: v.language) ?? Int.max }
        return installed.filter { $0.language.hasPrefix(lang) }
            .min { (rank($0), -$0.quality, $0.id) < (rank($1), -$1.quality, $1.id) }?.id
    }

    /// The voice of this Mac for these settings, or nil when voice is off.
    public static func make(_ s: SpeechSettings) -> SpeechEngine? {
        s.enabled ? SystemSpeech(voice: s.voice, rate: s.rate) : nil
    }
}

// MARK: - On-device

public final class SystemSpeech: NSObject, SpeechEngine, AVSpeechSynthesizerDelegate {
    public let name = "system"
    let synth = AVSpeechSynthesizer()
    let voice: AVSpeechSynthesisVoice?
    let rate: Float
    private var lines = SpokenLines()
    private let lock = NSLock()
    private static var now: TimeInterval { ProcessInfo.processInfo.systemUptime }

    public init(voice: String? = nil, rate: Double = 0.5) {
        self.voice = voice.flatMap { AVSpeechSynthesisVoice(identifier: $0) }
        // AVSpeechUtterance's own scale: 0...1, default 0.5.
        let lo = Double(AVSpeechUtteranceMinimumSpeechRate), hi = Double(AVSpeechUtteranceMaximumSpeechRate)
        self.rate = Float(lo + (hi - lo) * min(1, max(0, rate)))
        super.init()
        synth.delegate = self
    }

    public func speak(_ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        let u = AVSpeechUtterance(string: t)
        u.voice = voice ?? Self.voiceFor(t)
        u.rate = rate
        lock.withLock { lines.add(t, ObjectIdentifier(u), at: Self.now) }
        synth.speak(u)  // queued after anything still speaking
    }

    /// A line in another language than the system's gets an installed voice of its own; the one he picked always wins.
    private static func voiceFor(_ line: String) -> AVSpeechSynthesisVoice? {
        Speech.voiceID(for: line, system: Locale.preferredLanguages.first ?? "en", installed: installed).flatMap { AVSpeechSynthesisVoice(identifier: $0) }
    }

    private static let installed = AVSpeechSynthesisVoice.speechVoices().map { Speech.VoiceInfo(id: $0.identifier, language: $0.language, quality: $0.quality.rawValue) }

    public func stop() {
        lock.withLock { lines.end(at: Self.now) }
        synth.stopSpeaking(at: .immediate)
    }

    public var spokenLine: String { lock.withLock { lines.text(at: Self.now) } }

    public func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        lock.withLock { lines.end(ObjectIdentifier(utterance), at: Self.now) }
    }

    public var speaking: Bool { synth.isSpeaking }

    /// Installed voices for the Settings picker: (identifier, "Name (language)").
    public static var voices: [(id: String, name: String)] {
        AVSpeechSynthesisVoice.speechVoices()
            .sorted { ($0.language, $0.name) < ($1.language, $1.name) }
            .map { ($0.identifier, "\($0.name) (\($0.language))") }
    }
}
