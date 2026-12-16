import Testing
@testable import FreefallApp

@MainActor @Test func hisWordsShowAsHeSaysThemAndTheEarGetsScreenNamesThenAppNames() async {
    let ear = FakeEar(), session = FakeSession()
    var hints: [String] = [], shown: [String] = []
    let talk = Talk(mic: FakeMic(), makeEar: { h, onText, _, done in (hints, ear.onText) = (h, onText); done(ear) }, later: { _, _ in {} })
    talk.session = { session }
    talk.appNames = { ["Mail", "send"] + (1...70).map { "App\($0)" } }
    talk.onWords = { shown.append("\($0) \($1)") }
    talk.start()
    ear.onText?("search for Jev", true)
    await Talk.mainTurn()
    #expect(shown == ["search for Jev true"] && hints.prefix(3) == ["Reply", "Send", "Mail"] && hints.count == 62)  // no name twice, at most 60 apps
}

@Test func shownWordsHideLongNumbersAndNothingShowsInAPasswordAppOrToACapture() {
    func shown(_ w: String, _ password: Bool = false, _ capture: Bool = false) -> String? { Talk.shown(w, passwordApp: password, capturable: capture) }
    #expect(shown("pay 4111 1111 1111 1111 now") == "pay •••• now" && shown(String(repeating: "word ", count: 30))?.count == 60
        && shown("type hunter2", true) == nil && shown("type hunter2", false, true) == nil)
}
