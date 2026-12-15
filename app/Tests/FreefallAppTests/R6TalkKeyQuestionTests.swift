import Foundation
import Testing
@testable import FreefallApp

/// r6: while a question is up, Command+R never answers it: with the mic off it does not stop the task.
@Test func commandRWhileAQuestionWaitsNeverStopsTheTask() {
    var key = TalkKey()
    #expect(key.down(at: 0, listening: false, working: true, asking: true) != .stopEverything)
    #expect(key.down(at: 1, listening: true, working: true, asking: true) == .stopListening)
}
