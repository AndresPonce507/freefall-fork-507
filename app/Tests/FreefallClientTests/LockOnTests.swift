import CoreGraphics
import Testing
@testable import FreefallClient
@testable import FreefallCore

@Suite(.serialized) struct LockOnTests {
    @Test func bracketsCloseOnTheTargetOneAtATimeAndGoWithinASecond() {
        let m = BuddyModel(), t0 = BuddyModel.now
        m.lockOn(CGRect(x: 100, y: 200, width: 80, height: 30))
        m.lockOn(CGRect(x: 300, y: 400, width: 4, height: 4))  // a point-sized target gets a box worth looking at
        let locks = m.ink.filter { $0.shape == "lock" }
        #expect(locks.count == 1 && locks[0].rect.midX == 302 && locks[0].rect.width >= 24)
        m.advance(pointer: .zero, now: t0 + 1)
        #expect(m.ink.isEmpty)
    }

    @MainActor @Test func aClickLocksOnItsPointAndAScrollDoesNot() async throws {
        let o = OverlayController(); o.model.companion = false
        var cfg = SessionConfig()
        cfg.mode = .dryRun
        let s = ClientSession(config: cfg, overlay: o)
        s.latest = Mapping(shotW: 1000, shotH: 500, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 500, scale: 1))
        var done = 0
        s.events.commandDone = { _, _ in done += 1 }
        func run(_ line: String) async {
            s.queue = [WireCommand(cmdID: line, line: line, frameSeq: nil, mode: "dry-run")]
            let before = done
            s.pump()
            for _ in 0..<200 where done == before { try? await Task.sleep(nanoseconds: 10_000_000) }
        }
        await run("scroll 500 250 down 3")
        #expect(o.model.ink.isEmpty)
        await run("click 500 250")
        #expect(o.model.ink.first { $0.shape == "lock" }?.rect.midX == 500.5)
    }
}
