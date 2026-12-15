import Foundation

/// What Freefall tells people about the data it sends, and to whom. Pure, so
/// the wording is tested and the same in onboarding, the popover and the
/// menu bar.
public enum Disclosure {
    public static let anthropic = "Anthropic"

    /// Who receives data while Freefall runs: Anthropic through the Claude plan, nobody for the
    /// Demo. An old or unknown provider name reads as the Claude plan, so it can never read as
    /// "stays on this Mac".
    public static func recipients(provider: String) -> [String] {
        BrainLaunch.provider(named: provider).scripted ? [] : [anthropic]
    }

    /// Names for a sentence: "A", "A and B", "A, B and C".
    public static func list(_ names: [String]) -> String {
        switch names.count {
        case 0: return ""
        case 1: return names[0]
        default: return names.dropLast().joined(separator: ", ") + " and " + names[names.count - 1]
        }
    }

    /// The first-run screen, shown once before any frame is sent.
    public static func firstRun(recipients: [String]) -> String {
        guard !recipients.isEmpty else {
            return "Freefall reads your screen, your voice and the text of the app you are using on this Mac only, while it is running."
        }
        return "Freefall sends your screen, your voice and the text of the app you are using to \(list(recipients)), while it is running."
    }

    /// What the user agreed to: the set of companies named in the disclosure
    /// they accepted (nil before the first acceptance). Nothing goes to a
    /// company until the user accepts a disclosure that names it.
    public struct Consent: Equatable, Sendable {
        public private(set) var accepted: Set<String>?

        public init(accepted: Set<String>? = nil) { self.accepted = accepted }

        /// Companies in `recipients` not accepted yet (all of them before the
        /// first acceptance), in the order given.
        public func unaccepted(_ recipients: [String]) -> [String] {
            recipients.filter { !(accepted ?? []).contains($0) }
        }

        /// True when the disclosure was accepted once and covers everyone in
        /// `recipients`. An empty list (everything stays on this Mac) still
        /// needs the first acceptance.
        public func covers(_ recipients: [String]) -> Bool {
            accepted != nil && unaccepted(recipients).isEmpty
        }

        /// "I understand": the accepted set grows to include `recipients`.
        public mutating func accept(_ recipients: [String]) {
            accepted = (accepted ?? []).union(recipients)
        }

        /// The stored form (sorted names), nil before the first acceptance.
        public var stored: [String]? { accepted.map { $0.sorted() } }

        /// From UserDefaults. The old plain flag predates the Claude plan and
        /// never named Anthropic, so it covers no company.
        public static func load(stored: [String]?, legacyAccepted: Bool) -> Consent {
            if let stored { return Consent(accepted: Set(stored)) }
            return legacyAccepted ? Consent(accepted: []) : Consent()
        }
    }

    /// The extra line when the disclosure is shown again: who is new.
    public static func newRecipientsLine(_ new: [String]) -> String? {
        new.isEmpty ? nil : "New since you last agreed: \(list(new))."
    }

    /// The line under it, next to the Private mode link.
    public static let privateModeHint = "Private mode sends only the windows of one app you pick."

    /// The menu-bar line. While Freefall works on something (a task, push to
    /// talk): "Screen → Anthropic", "Safari → Anthropic". While idle
    /// frames stay with the brain on this Mac until you ask: "Shared with
    /// Anthropic when you ask".
    public static func menuBarTitle(capture: CaptureMode, targetApp: String?, recipients: [String], active: Bool = true) -> String {
        let app = targetApp.flatMap { $0.isEmpty ? nil : $0 }
        if capture == .app && app == nil { return "Private: no app picked" }
        if recipients.isEmpty { return "Stays on this Mac" }
        guard active else { return "Shared with \(list(recipients)) when you ask" }
        return "\(capture == .screen ? "Screen" : app ?? "") → \(recipients.joined(separator: ", "))"
    }

    /// The indicator sentence (tooltip, popover, Settings): what is sent, and
    /// to whom; while idle, that it is shared only when you ask.
    public static func indicator(capture: CaptureMode, targetApp: String?, recipients: [String], active: Bool = true) -> String {
        switch capture {
        case .screen:
            if recipients.isEmpty { return "Your screen, voice and app text stay on this Mac" }
            return active ? "Sending your screen, voice and app text to \(list(recipients))"
                : "Shared with \(list(recipients)) when you ask: your screen, voice and app text"
        case .app:
            guard let app = targetApp, !app.isEmpty else { return "Private mode: pick an app to share in Settings" }
            if recipients.isEmpty { return "Private: only \(app), and it stays on this Mac" }
            return active ? "Private: sending only \(app) to \(list(recipients))"
                : "Private: \(app) only, shared with \(list(recipients)) when you ask"
        }
    }
}
