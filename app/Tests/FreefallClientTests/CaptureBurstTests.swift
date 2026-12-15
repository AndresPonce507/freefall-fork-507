import Testing
@testable import FreefallClient

struct CaptureBurstTests {
    /// Times (s) at which a frame stream would be sent, as the capturer drives it.
    private func sent(_ b: inout CaptureBurst, at times: [Double], changed: Bool) -> [Double] {
        times.filter { t in
            guard changed else { return b.send(now: t, changed: false) }
            return b.examine(now: t) && b.send(now: t, changed: true)
        }
    }

    @Test func changedFramesInABurstPassAtMostEvery40ms() {
        var b = CaptureBurst(idleGap: 0.25, heartbeat: 1)
        b.begin(at: 0)
        let out = sent(&b, at: (0..<70).map { Double($0) / 100 }, changed: true)
        #expect(out.count >= 15)
        #expect(zip(out, out.dropFirst()).allSatisfy { $1 - $0 >= 0.04 - 1e-9 })
    }

    @Test func unchangedFramesGoOutAt250And650msOnly() {
        var b = CaptureBurst(idleGap: 0.25, heartbeat: 1)
        b.begin(at: 0)
        let times = (0..<14).map { Double($0) * 0.06 }  // 0.00 ... 0.78
        #expect(sent(&b, at: times, changed: false) == [times[5], times[11]])
    }

    @Test func outsideABurstTodaysRulesHold() {
        var b = CaptureBurst(idleGap: 0.25, heartbeat: 1)
        #expect([0.0, 0.1, 0.25].map { b.examine(now: $0) } == [true, false, true])
        let idle = sent(&b, at: (0..<64).map { Double($0) / 32 }, changed: false)  // 32 fps, 2 s, nothing changes
        #expect(idle == [0, 1])
    }
}
