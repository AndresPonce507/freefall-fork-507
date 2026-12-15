import CoreGraphics
import Testing
@testable import FreefallClient

/// r6: a question shows on the screen he is looking at, even when the icon was already up on the other one.
@Suite struct R6QuestionPlaceTests {
    @Test func aQuestionMovesToTheScreenWithHisPointer() {
        let left = TopScreen(id: 1, frame: CGRect(x: 0, y: 0, width: 1440, height: 900), menuBar: 24, notch: 0)
        let right = TopScreen(id: 2, frame: CGRect(x: 1440, y: 0, width: 2560, height: 1440), menuBar: 24, notch: 0)
        let m = BuddyModel()
        m.companion = false
        m.set(state: .working, text: "Working")
        m.placeTop(pointer: CGPoint(x: 300, y: 300), screens: [left, right])
        #expect(m.topSpot?.display == 1)
        // He goes to the other screen while it works; then it asks.
        m.requestConfirm(id: "q1", summary: "Send the message to Maria", countdown: 60)
        m.placeTop(pointer: CGPoint(x: 2400, y: 700), screens: [left, right])
        #expect(m.topSpot?.display == 2, "the question is on the screen he is not looking at")
    }

    @Test func aQuestionFollowsHimWhenHeMovesToAnotherScreenAndDoesNotJitterWithinOne() {
        let left = TopScreen(id: 1, frame: CGRect(x: 0, y: 0, width: 1440, height: 900), menuBar: 24, notch: 0)
        let right = TopScreen(id: 2, frame: CGRect(x: 1440, y: 0, width: 2560, height: 1440), menuBar: 24, notch: 0)
        let m = BuddyModel()
        m.companion = false
        m.requestConfirm(id: "q1", summary: "Send the message to Maria", countdown: 60)
        m.placeTop(pointer: CGPoint(x: 300, y: 300), screens: [left, right])
        let spot = m.topSpot
        m.placeTop(pointer: CGPoint(x: 900, y: 500), screens: [left, right])  // same screen: no move
        #expect(m.topSpot == spot)
        m.placeTop(pointer: CGPoint(x: 2400, y: 700), screens: [left, right])  // he moves: the question comes along
        #expect(m.topSpot?.display == 2)
    }
}
