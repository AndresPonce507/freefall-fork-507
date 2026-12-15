import FreefallClient
import Testing
@testable import FreefallApp
@testable import FreefallClient

/// A full stop ends in the label "Paused" and nothing after it: the pill, the dot and the Mac's arrow must go back to rest.
@MainActor @Test func aMinuteAfterAStopThePillIsGoneAndThePointerIsHisOwnAgain() {
    let model = BuddyModel()
    model.companion = false
    model.setLabel("Working")
    model.setLabel("Paused")
    let start = BuddyModel.now
    for s in stride(from: 0.0, through: 60, by: 0.5) { model.advance(pointer: .zero, now: start + s) }
    #expect(model.state == .idle, "the pill still says \(model.labelText) a minute after the stop")
    let activity = MenuBarActivity(label: BuddyState(label: "Paused"), microphoneOpen: false)
    #expect(!activity.isActive, "the menu-bar dot and the Freefall pointer stay on after a stop")
}
