// F2. Goes in app/Tests/FreefallClientTests/. Fails today: SessionEvents has no `halted`, so
// AppState never hears about Esc twice or the Stop button and leaves the mic open.
import Testing
@testable import FreefallClient
@testable import FreefallCore

@Test func everyStopPathTellsTheAppSoItCanCloseTheMic() {
    let s = ClientSession(config: SessionConfig())
    var halted = 0
    s.events.halted = { halted += 1 }
    s.userStop()            // popover Stop, overlay Stop, ⌘R "stop everything"
    s.userInput(.killAll)   // Esc twice
    #expect(halted == 2)
}
