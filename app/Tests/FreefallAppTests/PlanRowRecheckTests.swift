import Testing
@testable import FreefallApp
@testable import FreefallCore

@Test func theClaudeRowRechecksEveryTimeItAppears() {
    #expect(PlanRow.checksOnAppear(.claude, signIn: .plan))
}

@Test func models_section_shows_only_claude_plan() {
    #expect(PlanOption.offered.map(\.provider) == [ClaudePlan.providerName])
}
