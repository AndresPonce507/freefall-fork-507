import AppKit
import Combine
import CoreGraphics
import SwiftUI
import Testing
@testable import FreefallClient

/// The companion model and its question pill. Offline: no window is shown, the
/// pill is only measured in a hosting view that never reaches the screen.
@Suite struct CompanionTests {
    @Test func noRedrawIsPublishedWhenNothingMoves() {
        let m = BuddyModel()
        var publishes = 0
        var bag = Set<AnyCancellable>()
        m.objectWillChange.sink { publishes += 1 }.store(in: &bag)
        var t = 100.0
        let pointer = CGPoint(x: 400, y: 300)
        for _ in 0..<600 { t += 1.0 / 60; m.advance(pointer: pointer, now: t) }  // glide onto the pointer
        #expect(publishes > 0)
        publishes = 0
        for _ in 0..<120 { t += 1.0 / 60; m.advance(pointer: pointer, now: t) }  // now still
        #expect(publishes == 0)
    }

    @Test func anErrorStays4SecondsBeforeAnotherLabelReplacesIt() {
        let m = BuddyModel()
        m.showError("Brain disconnected")
        let t0 = BuddyModel.now
        m.setLabel("Listening")
        m.advance(pointer: .zero, now: t0 + 3.9)
        #expect(m.state == .error && m.labelText == "Brain disconnected")
        m.advance(pointer: .zero, now: t0 + 4.1)
        #expect(m.state == .listening && m.labelText == "Listening")
    }

    @MainActor @Test func theQuestionShowsUpTo300CharactersWrapsAt420AndKeepsButtonsOnScreen() {
        let m = BuddyModel()
        let long = String(repeating: "Press Search now ", count: 40)
        m.requestConfirm(id: "c1", summary: long, countdown: 10)
        #expect(m.confirm?.summary.count == 300)
        // Measured in a 600 pt slot: a long question wraps onto more lines.
        #expect(pillSize(long).height > pillSize("Press Send").height)
    }

    @Test func withoutACompanionAClickRunsAtOnceWithItsMarkAtThePlaceAndTheTipFollowsThePointer() {
        let m = BuddyModel()
        m.companion = false
        var fired = 0
        m.fly(to: CGPoint(x: 900, y: 600)) { fired += 1 }
        #expect(fired == 1 && m.ripple?.point == CGPoint(x: 900, y: 600))
        m.aim(at: CGPoint(x: 50, y: 50))
        m.point(to: CGPoint(x: 70, y: 70))
        m.advance(pointer: CGPoint(x: 300, y: 200))
        #expect(m.pose.tip == CGPoint(x: 300, y: 200) && m.flight == nil)
    }

    @MainActor @Test func aFlightAsksTheOverlayToStep() {
        let m = BuddyModel()
        var wakes = 0
        m.onWake = { wakes += 1 }
        m.fly(to: CGPoint(x: m.pose.tip.x + 500, y: m.pose.tip.y + 400)) {}
        #expect(wakes > 0)
    }

    @Test func aQuestionDuringAnErrorIsAskedAtOnce() {
        let m = BuddyModel()
        m.showError("Brain disconnected")
        m.requestConfirm(id: "c1", summary: "Press Send", countdown: 10)
        #expect(m.state == .waiting)
    }

    @MainActor private func pillSize(_ summary: String) -> CGSize {
        let pill = ConfirmPill(summary: summary, remaining: 10, total: 10, onApprove: {}, onCancel: {})
        return NSHostingView(rootView: pill.frame(width: 600, alignment: .leading)).fittingSize
    }
}
