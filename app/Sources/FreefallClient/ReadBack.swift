import ApplicationServices
import Foundation

/// "Read it back": the focused field's draft is read to him on this Mac, word for word. Its text goes to no engine, log or file;
/// the engine only learns how many characters were read. For five minutes after, an edit in that same field speaks just the sentence it
/// changed; a rewrite of most of it gets a short notice, never the new text.
final class ReadBack {
    static let limit = 2000
    static let memorySeconds = 300.0

    struct Field: Equatable {
        var text: String?
        var secure = false
        var id: NSObject?
    }

    static let rewritten = "The draft changed a lot. Say read it back to hear it."

    /// Two handles to the same on-screen field are equal; a browser's one pid covers every tab, so the pid alone is not enough.
    private final class Handle: NSObject {
        let element: AXUIElement
        init(_ element: AXUIElement) { self.element = element }
        override func isEqual(_ other: Any?) -> Bool { (other as? Handle).map { CFEqual(element, $0.element) } ?? false }
    }

    /// The focused field of an app, or nothing in it that reads as text. A secure field never gives its text.
    var field: (pid_t) -> Field = { pid in
        guard let f = AXNode.application(pid: pid).focused, f.isText || f.isSecure else { return Field() }
        return Field(text: f.isSecure ? nil : f.value, secure: f.isSecure, id: Handle(f.element))
    }
    var now: () -> Double = { ProcessInfo.processInfo.systemUptime }
    private var heard: (pid: pid_t, id: NSObject?, text: String, at: Double)?

    /// What to say for the whole draft: its first `limit` characters (cut between words), then how many words were left out.
    static func whole(_ draft: String) -> String {
        guard draft.count > limit else { return draft }
        let words = draft.split(whereSeparator: \.isWhitespace)
        var kept = 0, used = 0
        while kept < words.count, used + words[kept].count + 1 <= limit { used += words[kept].count + 1; kept += 1 }
        return words[..<kept].joined(separator: " ") + ". And \(words.count - kept) more words."
    }

    /// The sentences of `new` that `old` did not have. When most of the draft changed, or only sentences went, a short notice instead.
    static func changed(from old: String, to new: String) -> String? {
        guard old != new else { return nil }
        var had = sentences(old).reduce(into: [String: Int]()) { $0[$1, default: 0] += 1 }
        let all = sentences(new)
        var fresh: [String] = []
        for s in all { if had[s, default: 0] > 0 { had[s]! -= 1 } else { fresh.append(s) } }
        return fresh.isEmpty || fresh.count * 2 > all.count ? rewritten : fresh.joined(separator: " ")
    }

    private static func sentences(_ text: String) -> [String] {
        var out: [String] = []
        text.enumerateSubstrings(in: text.startIndex..., options: .bySentences) { s, _, _, _ in
            if let s = s?.trimmingCharacters(in: .whitespacesAndNewlines), !s.isEmpty { out.append(s) }
        }
        return out
    }

    func remember(pid: pid_t, field: Field, draft: String) { heard = (pid, field.id, draft, now()) }

    /// True while he heard a draft in this app less than five minutes ago; an older one is forgotten here, so it is not kept in RAM.
    func armed(pid: pid_t) -> Bool {
        if let h = heard, now() - h.at >= Self.memorySeconds { heard = nil }
        return heard?.pid == pid
    }

    /// After an edit in the very field he heard: what changed in it (and remembered as the draft now), or nil. Any other field says nothing.
    func afterEdit(pid: pid_t, field: Field, draft: String) -> String? {
        guard armed(pid: pid), let h = heard, let id = h.id, id.isEqual(field.id) else { return nil }
        if draft.allSatisfy(\.isWhitespace) { heard = nil; return nil }  // sent or cleared: there is no draft to speak of
        heard?.text = draft
        return Self.changed(from: h.text, to: draft)
    }
}
