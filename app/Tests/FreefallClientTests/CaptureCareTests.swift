import CoreGraphics
import FreefallCore
import Testing
@testable import FreefallClient

struct CaptureCareTests {
    @Test func captureStartsAgainAfterAnErrorOrWakeAndNeverLoopsHot() {
        var k = CaptureKeeper()
        #expect([k.restart(.error), k.restart(.error), k.restart(.error)] == [0.5, 1, 2])
        #expect(k.restart(.wake) == 1)
        k.delivered()
        #expect(k.restart(.error) == 0.5)
        #expect((0..<20).map { _ in k.restart(.error) }.max() == 30)
    }

    @Test func captureMovesToTheDisplayHeWorksOn() {
        let a = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1440, heightPt: 900, scale: 2)
        let b = DisplayGeometry(id: 2, x: 1440, y: 0, widthPt: 1920, heightPt: 1080, scale: 1)
        var w = DisplayWatch()
        #expect(w.next(pointer: CGPoint(x: 1500, y: 10), displays: [a, b], current: a) == nil)  // wait for a second look
        #expect(w.next(pointer: CGPoint(x: 1500, y: 10), displays: [a, b], current: a) == b)
        #expect(w.next(pointer: CGPoint(x: 10, y: 10), displays: [a, b], current: a) == nil)
        var moreSpace = a
        moreSpace.widthPt = 1710
        #expect(w.next(pointer: CGPoint(x: 10, y: 10), displays: [moreSpace, b], current: a) == moreSpace)
        #expect(w.next(pointer: CGPoint(x: 1500, y: 10), displays: [b], current: a) == b)
    }

    @Test func whileOffNothingIsExaminedOrSent() {
        var b = CaptureBurst(idleGap: 0.25, heartbeat: 1)
        b.on = false
        b.begin(at: 0)
        let times = (0..<96).map { Double($0) / 32 }
        #expect(times.filter { b.examine(now: $0) || b.send(now: $0, changed: true) }.isEmpty)
        #expect(b.nextDue(now: 3, refused: true) == nil)
    }

    @Test func turningOnSendsOneFrameAtOnce() {
        var b = CaptureBurst(idleGap: 0.25, heartbeat: 1)
        b.on = false
        b.turnOn()
        #expect(b.nextDue(now: 5, refused: false) == 5)
        #expect(b.examine(now: 5) && b.send(now: 5, changed: false))
        #expect(b.nextDue(now: 5, refused: false) == nil)
        #expect(b.examine(now: 5.25) && !b.send(now: 5.25, changed: false))
    }

    @Test func aChangeThatIsOnlyThePointerIsNotAChange() {
        var gate = FrameGate()
        let (w, h) = (1280, 800)
        let blank = [UInt8](repeating: 80, count: FrameGate.cols * FrameGate.rows)
        func drawn(at cell: Int) -> [UInt8] { var g = blank; g[cell] = 200; return g }
        let atA = 20 * FrameGate.cols + 20, atB = 20 * FrameGate.cols + 30  // cells ~5 px wide
        #expect(gate.feed(drawn(at: atA), width: w, height: h, pointer: CGPoint(x: 100, y: 100)) != nil)
        #expect(gate.feed(drawn(at: atB), width: w, height: h, pointer: CGPoint(x: 150, y: 100)) == nil)
        var typed = drawn(at: atB)
        typed[100 * FrameGate.cols + 200] = 200
        #expect(gate.feed(typed, width: w, height: h, pointer: CGPoint(x: 150, y: 100)) != nil)
        var clicked = typed
        clicked[21 * FrameGate.cols + 30] = 200  // next to a pointer that did not move
        #expect(gate.feed(clicked, width: w, height: h, pointer: CGPoint(x: 150, y: 100)) != nil)
    }

    @Test func aClickResultNextToAPointerThatStoppedCounts() {
        var gate = FrameGate()
        let (w, h) = (1280, 800)
        let blank = [UInt8](repeating: 80, count: FrameGate.cols * FrameGate.rows)
        func drawn(at cell: Int) -> [UInt8] { var g = blank; g[cell] = 200; return g }
        _ = gate.feed(drawn(at: 20 * FrameGate.cols + 20), width: w, height: h, pointer: CGPoint(x: 100, y: 100))
        let pointed = drawn(at: 80 * FrameGate.cols + 120)  // he points at a checkbox: only the pointer moved
        #expect(gate.feed(pointed, width: w, height: h, pointer: CGPoint(x: 600, y: 400)) == nil)
        var ticked = pointed
        ticked[81 * FrameGate.cols + 123] = 10  // Freefall ticks it; the pointer has not moved since
        #expect(gate.feed(ticked, width: w, height: h, pointer: CGPoint(x: 600, y: 400)) != nil)
    }
}
