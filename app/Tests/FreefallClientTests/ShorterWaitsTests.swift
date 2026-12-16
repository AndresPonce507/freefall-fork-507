import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient

@Suite struct ShorterWaitsTests {
    @Test func aDisplaySwitchRestartsCaptureAtOnceButAWakeStillWaits() {
        var k = CaptureKeeper()
        #expect(k.restart(.display) == 0)
        #expect(k.restart(.wake) == 1)
    }

    @Test func aRevisionWithNoNewSpeechDoesNotRestartTheQuietClock() {
        var u = UtteranceText()
        u.hear("scroll down", final: false, at: 1, audioMoved: 1)
        #expect(u.hear("Scroll down.", final: true, at: 1.5, audioMoved: 0.01) == false)
        #expect(abs(u.wait(at: 1.5) - 0.2) < 1e-9)  // 0.7 s of quiet counted from the last words, not from the revision
        #expect(u.hear("scroll down the page", final: false, at: 1.6, audioMoved: 0.01) == true)  // more words are new speech
        #expect(abs(u.wait(at: 1.6) - 1.1) < 1e-9)
        var v = UtteranceText()
        v.hear("scroll down to the bottom", final: false, at: 1, audioMoved: 1)
        #expect(v.hear("Scroll down", final: true, at: 1.6, audioMoved: 0) == true)  // a shorter text is not a mere revision
    }

    @Test func aTableAndAListShowTheirVisibleRowsWhenTheAppAnswers() {
        func read(_ role: String, _ d: [AXSlot: Any]) -> AXReading<Int> {
            AXReading(values: AXSlot.allCases.map { (slot) -> Any? in slot == .role ? role : d[slot] }, node: { $0 as? Int })
        }
        #expect(read("AXTable", [.children: [1, 2, 3, 4], .visibleRows: [3, 4]]).children == [3, 4])
        #expect(read("AXList", [.children: [1, 2, 3], .visibleChildren: [2]]).children == [2])
        #expect(read("AXTable", [.children: [1, 2]]).children == [1, 2])
        #expect(read("AXGroup", [.children: [1, 2], .visibleChildren: [2]]).children == [1, 2])
    }

    struct Kid { var role: String, kids: [Kid] = [] }

    @Test func oneTimedWalkTakesTheFirstWebAreaElseTheFirstScrollArea() {
        func find(_ root: Kid, _ tick: Double = 0) -> Kid? {
            var t = 0.0
            return AreaWalk.find(root, now: { t += tick; return t }, read: { ($0.role, $0.kids) })
        }
        let web = Kid(role: "AXWebArea"), scroll = Kid(role: "AXScrollArea")
        #expect(find(Kid(role: "AXWindow", kids: [scroll, Kid(role: "AXGroup", kids: [web])]))?.role == "AXWebArea")
        #expect(find(Kid(role: "AXWindow", kids: [Kid(role: "AXGroup"), scroll]))?.role == "AXScrollArea")
        // each clock read costs 40 ms: the 0.1 s clock is out before the web area, so the scroll area seen by then is used
        let late = Kid(role: "AXWindow", kids: [scroll, Kid(role: "AXGroup", kids: [Kid(role: "AXGroup", kids: [web])])])
        #expect(find(late, 0.04)?.role == "AXScrollArea")
    }
}
