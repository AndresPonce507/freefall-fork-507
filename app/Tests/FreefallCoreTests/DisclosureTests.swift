import Foundation
import Testing
@testable import FreefallCore

@Suite struct DisclosureTests {
    @Test func firstRunTextNamesTheProvider() {
        #expect(Disclosure.firstRun(recipients: ["Anthropic"])
            == "Freefall sends your screen, your voice and the text of the app you are using to Anthropic, while it is running.")
        #expect(Disclosure.firstRun(recipients: ["Acme", "Globex", "Anthropic"])
            == "Freefall sends your screen, your voice and the text of the app you are using to Acme, Globex and Anthropic, while it is running.")
        #expect(Disclosure.firstRun(recipients: []).contains("on this Mac only"))
    }

    @Test func recipients_are_anthropic_only() {
        for name in ["Claude plan", "ChatGPT plan", "OpenAI", "Gemini", "nonsense"] {
            #expect(Disclosure.recipients(provider: name) == ["Anthropic"], "\(name)")
        }
    }

    @Test func demo_recipients_stay_on_this_mac() {
        #expect(Disclosure.recipients(provider: "Demo").isEmpty)
    }

    /// Stored as the accepted set; the old plain flag predates Anthropic, so it covers no company.
    @Test func consentLoadsTheSetAndTheOldFlagNeverCoversAnthropic() {
        #expect(Disclosure.Consent.load(stored: ["OpenAI"], legacyAccepted: true).stored == ["OpenAI"])
        let old = Disclosure.Consent.load(stored: nil, legacyAccepted: true)
        #expect(old.covers([]) && !old.covers(["Anthropic"]))  // a Demo user who accepted before is not asked again
        for stored in ["OpenAI", "ChatGPT plan"] { #expect(BrainLaunch.migrated(stored: stored, consent: old) == .askFirst, Comment(rawValue: stored)) }
        #expect(BrainLaunch.migrated(stored: "Demo", consent: old) == .use("Demo"))
        #expect(Disclosure.Consent.load(stored: nil, legacyAccepted: false).accepted == nil)
        #expect(Disclosure.Consent.load(stored: [], legacyAccepted: false).covers([]))
    }

    /// Idle: frames stay with the brain on this Mac until you ask.
    @Test func idleIndicatorSaysSharedWhenYouAsk() {
        #expect(Disclosure.menuBarTitle(capture: .screen, targetApp: nil, recipients: ["Anthropic"], active: false)
            == "Shared with Anthropic when you ask")
        #expect(Disclosure.menuBarTitle(capture: .app, targetApp: "Safari", recipients: ["Anthropic", "Globex"], active: false)
            == "Shared with Anthropic and Globex when you ask")
        #expect(Disclosure.indicator(capture: .screen, targetApp: nil, recipients: ["Anthropic"], active: false)
            .hasPrefix("Shared with Anthropic when you ask"))
        #expect(!Disclosure.indicator(capture: .screen, targetApp: nil, recipients: ["Anthropic"], active: false).contains("Sending"))
        #expect(Disclosure.menuBarTitle(capture: .app, targetApp: nil, recipients: ["Anthropic"]) == "Private: no app picked")
        #expect(Disclosure.menuBarTitle(capture: .screen, targetApp: nil, recipients: []) == "Stays on this Mac")
    }

    @Test func indicatorSaysWhatAndToWhom() {
        #expect(Disclosure.indicator(capture: .screen, targetApp: nil, recipients: ["Anthropic"])
            == "Sending your screen, voice and app text to Anthropic")
        #expect(Disclosure.indicator(capture: .app, targetApp: "Safari", recipients: ["Anthropic", "Globex"])
            == "Private: sending only Safari to Anthropic and Globex")
        #expect(Disclosure.indicator(capture: .app, targetApp: nil, recipients: ["Anthropic"]).contains("pick an app"))
        #expect(Disclosure.indicator(capture: .screen, targetApp: nil, recipients: []) == "Your screen, voice and app text stay on this Mac")
        #expect(Disclosure.menuBarTitle(capture: .screen, targetApp: nil, recipients: ["Anthropic", "Globex"]) == "Screen → Anthropic, Globex")
        #expect(Disclosure.menuBarTitle(capture: .app, targetApp: "Safari", recipients: ["Anthropic"]) == "Safari → Anthropic")
    }

    @Test func sessionCreateCarriesCaptureAndConfirmations() throws {
        let d = DisplayInfo(id: 1, widthPt: 100, heightPt: 100, scale: 2, originX: 0, originY: 0)
        let screen = try JSONSerialization.jsonObject(with: JSONEncoder().encode(
            SessionCreate(displays: [d], mode: .background, inputBackend: "ax+pid"))) as? [String: Any]
        #expect(screen?["capture"] as? String == "screen")
        #expect(screen?["confirmations"] == nil)  // default on: not sent
        let priv = try JSONSerialization.jsonObject(with: JSONEncoder().encode(
            SessionCreate(displays: [d], mode: .background, inputBackend: "ax+pid", targetApp: "FixtureApp",
                          capture: .app, confirmations: false))) as? [String: Any]
        #expect(priv?["capture"] as? String == "app")
        #expect(priv?["confirmations"] as? Bool == false)
    }
}
