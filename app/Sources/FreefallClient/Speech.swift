import AVFoundation
import Foundation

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
    /// A line is being spoken or waits to be. The microphone ignores what it hears meanwhile.
    var speaking: Bool { get }
}

extension SpeechEngine {
    public var speaking: Bool { false }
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

public enum Speech {
    /// The voice of this Mac for these settings, or nil when voice is off.
    public static func make(_ s: SpeechSettings) -> SpeechEngine? {
        s.enabled ? SystemSpeech(voice: s.voice, rate: s.rate) : nil
    }
}

// MARK: - On-device

public final class SystemSpeech: SpeechEngine {
    public let name = "system"
    let synth = AVSpeechSynthesizer()
    let voice: AVSpeechSynthesisVoice?
    let rate: Float

    public init(voice: String? = nil, rate: Double = 0.5) {
        self.voice = voice.flatMap { AVSpeechSynthesisVoice(identifier: $0) }
        // AVSpeechUtterance's own scale: 0...1, default 0.5.
        let lo = Double(AVSpeechUtteranceMinimumSpeechRate), hi = Double(AVSpeechUtteranceMaximumSpeechRate)
        self.rate = Float(lo + (hi - lo) * min(1, max(0, rate)))
    }

    public func speak(_ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        let u = AVSpeechUtterance(string: t)
        u.voice = voice
        u.rate = rate
        synth.speak(u)  // queued after anything still speaking
    }

    public func stop() { synth.stopSpeaking(at: .immediate) }

    public var speaking: Bool { synth.isSpeaking }

    /// Installed voices for the Settings picker: (identifier, "Name (language)").
    public static var voices: [(id: String, name: String)] {
        AVSpeechSynthesisVoice.speechVoices()
            .sorted { ($0.language, $0.name) < ($1.language, $1.name) }
            .map { ($0.identifier, "\($0.name) (\($0.language))") }
    }
}
