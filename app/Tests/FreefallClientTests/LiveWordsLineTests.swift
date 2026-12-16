import Testing
@testable import FreefallClient

@Test func hisWordsOnTheCapsuleGiveWayToWhatItDoesButItsOwnSentenceStays() {
    let m = BuddyModel()
    m.transcript("search for Jev")
    m.setLabel("Working", detail: "type")
    #expect(m.bubble == nil)
    m.say("Found it")
    m.setLabel("Working", detail: "type")
    #expect(m.bubble?.text == "Found it")
}
