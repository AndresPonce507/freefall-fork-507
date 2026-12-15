import Testing
@testable import FreefallApp

@Test func aQuickPressStartsListeningAndStaysOnAfterRelease() {
    var key = TalkKey()
    #expect(key.down(at: 0, listening: false, working: false) == .startListening)
    #expect(key.up(at: 0.2) == .nothing)
}

@Test func aSecondPressTurnsListeningOff() {
    var key = TalkKey()
    _ = key.down(at: 0, listening: false, working: false)
    _ = key.up(at: 0.2)
    #expect(key.down(at: 1, listening: true, working: false) == .stopListening)
    #expect(key.up(at: 1.1) == .nothing)
}

@Test func aLongHoldEndsListeningOnRelease() {
    var key = TalkKey()
    #expect(key.down(at: 0, listening: false, working: false) == .startListening)
    #expect(key.up(at: 2) == .stopListening)
}

@Test func aPressWhileATaskRunsStopsEverything() {
    var key = TalkKey()
    #expect(key.down(at: 0, listening: false, working: true) == .stopEverything)
    #expect(key.up(at: 0.1) == .nothing)
}

@Test func aPressWhileListeningOnlyClosesTheMicrophoneAndTheTaskGoesOn() {
    var key = TalkKey()
    #expect(key.down(at: 0, listening: true, working: true) == .stopListening)
    #expect(key.down(at: 0.3, listening: false, working: true) == .stopEverything, "off and a task: the next press stops it")
}
