import AppKit
import FreefallCore

/// What a failure or a finished task earns: his line when a voice is on, else a short tone. Pure, so tests never play one.
struct Cues {
    enum Tone: Equatable { case low, high }
    static let gap = 5.0, longTask = 3.0
    static let notFailures: Set<String> = ["paused", "resume"]  // he took over: nothing went wrong
    var now: () -> Double = { BuddyModel.now }
    private var lastFailure = -Double.infinity, lastSpoke = -Double.infinity
    private var started: [String: Double] = [:]

    mutating func spoke() { lastSpoke = now() }

    /// A failure: the first sentence without the quoted request when a voice is on, else one low tone; never twice within 5 s.
    mutating func failure(_ e: ErrorEvent, voice: Bool) -> (say: String?, tone: Tone?) {
        let t = now()
        guard !Self.notFailures.contains(e.code), t - lastFailure >= Self.gap else { return (nil, nil) }
        lastFailure = t
        guard voice else { return (nil, .low) }
        lastSpoke = t
        return (Self.sentence(e.message), nil)
    }

    /// A task's update: a high note when it ends done after 3 s or more and no line was spoken meanwhile.
    mutating func task(_ id: String, state: String) -> Tone? {
        if state == "active" { started[id] = started[id] ?? now(); return nil }
        guard let s = started.removeValue(forKey: id), state == "done" else { return nil }
        return now() - s >= Self.longTask && lastSpoke < s ? .high : nil
    }

    static func sentence(_ message: String) -> String {
        var text = Substring(message), lead = ""
        if text.hasPrefix("“"), let close = text.firstIndex(of: "”") { text = text[text.index(after: close)...].drop { $0 == " " }; lead = "That " }
        return lead + String(text.prefix { $0 != "." }.prefix(120))
    }
}

extension Cues.Tone {
    func play() {
        let sound = NSSound(named: self == .low ? "Basso" : "Tink")
        sound?.volume = 0.4
        sound?.play()
    }
}
