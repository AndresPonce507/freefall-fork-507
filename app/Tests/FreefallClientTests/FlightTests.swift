import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient

/// Flight timing and the aim point. Offline: nothing is drawn or posted.
@Suite struct FlightTests {
    @Test func longestFlightTakesPointTwoTwoSeconds() {
        #expect(Theme.Buddy.flightDuration(5000) == 0.22)
    }

    @Test func actionFiresOnLandingWithNoExtraDelay() {
        let m = BuddyModel()
        var fired = 0
        m.fly(to: CGPoint(x: 700, y: 500)) { fired += 1 }
        let f = m.flight!
        let landing = f.startTime + f.duration
        m.advance(pointer: .zero, now: landing - 0.001)
        #expect(fired == 0)
        m.advance(pointer: .zero, now: landing)
        #expect(fired == 1)
        m.advance(pointer: .zero, now: landing + 1)
        #expect(fired == 1)  // exactly once
    }

    @Test func aimThenFlyToTheSameSpotLandsAtOnce() {
        let m = BuddyModel()
        let spot = CGPoint(x: 640, y: 300)
        m.aim(at: spot)
        let t0 = BuddyModel.now
        m.advance(pointer: .zero, now: t0 + 1)
        #expect(hypot(m.pose.tip.x - spot.x, m.pose.tip.y - spot.y) < 1)  // aim took it there
        var fired = 0
        m.fly(to: spot) { fired += 1 }
        #expect(m.flight == nil && m.pose.tip == spot)
        m.advance(pointer: .zero, now: t0 + 1.01)
        #expect(fired == 1)
    }

    @Test func anAimDuringAFlightWaitsForTheClickThenTheCompanionGoesThere() {
        let m = BuddyModel()
        var fired = 0
        m.fly(to: CGPoint(x: 700, y: 500)) { fired += 1 }
        let f = m.flight!
        let mid = f.startTime + f.duration / 2
        m.advance(pointer: .zero, now: mid)
        m.aim(at: CGPoint(x: 100, y: 100))
        m.aim(at: CGPoint(x: 200, y: 150))  // the last aim wins
        m.advance(pointer: .zero, now: f.startTime + f.duration)
        #expect(fired == 1 && hypot(m.pose.tip.x - 700, m.pose.tip.y - 500) < 1)  // still on the click
        m.advance(pointer: .zero, now: f.startTime + f.duration + 1)
        #expect(hypot(m.pose.tip.x - 200, m.pose.tip.y - 150) < 1)
    }

    @Test func aimNilLetsTheCompanionFollowThePointerAgain() {
        let m = BuddyModel()
        m.aim(at: CGPoint(x: 640, y: 300))
        let t0 = BuddyModel.now
        for i in 1...60 { m.advance(pointer: .zero, now: t0 + Double(i) / 60) }
        #expect(abs(m.pose.tip.x - 640) < 0.5 && abs(m.pose.tip.y - 300) < 0.5)  // waits at the aim point
        m.aim(at: nil)
        for i in 61...180 { m.advance(pointer: .zero, now: t0 + Double(i) / 60) }
        #expect(abs(m.pose.tip.x - 24) < 1 && abs(m.pose.tip.y - 20) < 1)  // rest offset from the pointer at 0,0
    }
}
