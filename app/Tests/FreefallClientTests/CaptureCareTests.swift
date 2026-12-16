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

    @Test func aMouseMoveChangesNothingBecauseThePictureLeavesThePointerOut() {
        let capturer = ScreenCapturer(options: CaptureOptions(), clock: SessionClock(), onFrame: { _ in })
        let area = DisplayGeometry(id: 0, x: 0, y: 0, widthPt: 1440, heightPt: 900, scale: 2)
        #expect(!capturer.configuration(for: area).showsCursor)
    }

    @Test func aClickResultCountsAsAChange() {
        var gate = FrameGate()
        let (w, h) = (1280, 800)
        let blank = [UInt8](repeating: 80, count: FrameGate.cols * FrameGate.rows)
        _ = gate.feed(blank, width: w, height: h)
        #expect(gate.feed(blank, width: w, height: h) == nil)
        var ticked = blank
        ticked[81 * FrameGate.cols + 123] = 10  // Freefall ticks a box
        #expect(gate.feed(ticked, width: w, height: h) != nil)
    }
}
