import Testing
@testable import FreefallApp
@testable import FreefallCore

/// What the app starts with when it loads a choice an older version stored.
@Suite struct StartingChoiceTests {
    @Test func old_openai_choice_starts_on_claude_plan() {
        let oldFlag = Disclosure.Consent(accepted: [])  // the old plain "accepted" flag named no company
        let anthropic = Disclosure.Consent(accepted: ["Anthropic"])
        for consent in [oldFlag, anthropic] {
            for old in ["OpenAI", "ChatGPT plan", "Gemini"] {
                let c = AppState.startingChoice(provider: old, model: "gpt-6-luna", consent: consent)
                #expect(BrainLaunch.spec(provider: c.provider, model: c.model) == "claude-plan:claude-sonnet-5-5", "\(old)")
                // His screen goes nowhere until the sharing sheet names Anthropic and he accepts it.
                #expect(consent.covers(Disclosure.recipients(provider: c.provider)) == (consent == anthropic), "\(old)")
            }
        }
        let kept = AppState.startingChoice(provider: "Claude plan", model: "claude-opus-5", consent: anthropic)
        #expect(BrainLaunch.spec(provider: kept.provider, model: kept.model) == "claude-plan:claude-opus-5")
        #expect(AppState.startingChoice(provider: "Demo", model: "demo", consent: oldFlag).provider == "Demo")
        let fresh = AppState.startingChoice(provider: nil, model: nil, consent: Disclosure.Consent())  // nothing stored yet
        #expect(BrainLaunch.spec(provider: fresh.provider, model: fresh.model) == "claude-plan:claude-sonnet-5-5")
    }
}
