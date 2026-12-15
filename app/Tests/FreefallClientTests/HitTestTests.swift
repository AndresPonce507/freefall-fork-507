import CoreGraphics
import Testing
@testable import FreefallClient

@Suite struct HitWalkTests {
    struct FakeNode {
        let name: String
        let rect: CGRect
        var kids: [FakeNode] = []
    }

    @Test func smallestElementHoldingThePointWins() {
        let button = FakeNode(name: "button", rect: CGRect(x: 10, y: 10, width: 20, height: 20))
        let group = FakeNode(name: "group", rect: CGRect(x: 0, y: 0, width: 100, height: 100), kids: [button])
        let window = FakeNode(name: "window", rect: CGRect(x: 0, y: 0, width: 400, height: 400), kids: [group])
        let hit = HitWalk.smallest(roots: [window], at: CGPoint(x: 15, y: 15), now: { 0 },
                                   frame: { $0.rect }, children: { $0.kids })
        #expect(hit?.name == "button")
    }

    @Test func walkStopsAtItsTimeLimitWithTheBestSoFar() {
        // Ten nested boxes, each smaller than the last. Every clock read costs 10 ms, so the 50 ms budget runs out part way down.
        var chain = FakeNode(name: "box9", rect: CGRect(x: 0, y: 0, width: 1, height: 1))
        for i in (0..<9).reversed() {
            let side = CGFloat(10 - i)
            chain = FakeNode(name: "box\(i)", rect: CGRect(x: 0, y: 0, width: side, height: side), kids: [chain])
        }
        var clock = 0.0
        let hit = HitWalk.smallest(roots: [chain], at: CGPoint(x: 0.5, y: 0.5), now: { clock += 0.01; return clock },
                                   frame: { $0.rect }, children: { $0.kids })
        #expect(hit?.name == "box3")
    }
}
