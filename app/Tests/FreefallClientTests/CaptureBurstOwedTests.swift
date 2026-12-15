import Testing
@testable import FreefallClient

// Review of lane burst, F1 + F2. Fails today: CaptureBurst cannot say when a
// frame is owed without a new ScreenCaptureKit callback, so a refused last
// change and the 250/650 ms marks are lost on a screen that then goes still.
struct CaptureBurstOwedTests {
    @Test func aRefusedChangeIsOwedWhenTheGapEnds() {
        var b = CaptureBurst(idleGap: 0.25, heartbeat: 1)
        b.begin(at: 0)
        let sent = b.examine(now: 0) && b.send(now: 0, changed: true)
        let examined = b.examine(now: 0.03)  // 30 fps stream: the next frame is refused
        #expect(sent && !examined)
        #expect(b.nextDue(now: 0.03, refused: true) == 0.04)
    }

    @Test func theMarksAreOwedWithoutAnyCallback() {
        var b = CaptureBurst(idleGap: 0.25, heartbeat: 1)
        b.begin(at: 0)
        #expect(b.nextDue(now: 0, refused: false) == 0.25)
        let sent = b.send(now: 0.25, changed: false)
        #expect(sent)
        #expect(b.nextDue(now: 0.25, refused: false) == 0.65)
    }
}
