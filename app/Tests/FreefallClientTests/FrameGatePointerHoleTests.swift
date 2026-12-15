import CoreGraphics
import Testing
@testable import FreefallClient

// Save as app/Tests/FreefallClientTests/FrameGatePointerHoleTests.swift. Fails on 64f6547.
struct FrameGatePointerHoleTests {
    @Test func aChangeUnderTheMovingPointerIsReportedOnceItStops() {
        let blank = [UInt8](repeating: 80, count: FrameGate.cols * FrameGate.rows)
        var g = FrameGate(threshold: 6)
        _ = g.feed(blank, width: 1280, height: 800, pointer: CGPoint(x: 100, y: 100))
        var grid = blank
        grid[62 * FrameGate.cols + 62] = 120   // under the new pointer spot (300, 300)
        grid[150 * FrameGate.cols + 240] = 120 // far away, so the baseline moves on
        _ = g.feed(grid, width: 1280, height: 800, pointer: CGPoint(x: 300, y: 300))
        // Pointer stopped: the change it hid must now be in a box.
        #expect(g.feed(grid, width: 1280, height: 800, pointer: CGPoint(x: 300, y: 300)) != nil)
        #expect(g.boxes.contains { 310 >= $0[0] && 310 < $0[0] + $0[2] && 310 >= $0[1] && 310 < $0[1] + $0[3] })
    }
}
