import Testing
@testable import FreefallClient

struct FrameGateBoxesTests {
    private let blank = [UInt8](repeating: 80, count: FrameGate.cols * FrameGate.rows)

    private func gate() -> FrameGate {
        var g = FrameGate(threshold: 6)
        _ = g.feed(blank, width: 1280, height: 800)
        return g
    }

    private func touch(_ grid: inout [UInt8], _ col: Int, _ row: Int) { grid[row * FrameGate.cols + col] = 120 }

    @Test func twoFarApartChangesGiveTwoBoxesAndTheSameUnion() {
        var g = gate()
        var grid = blank
        touch(&grid, 9, 10)
        touch(&grid, 240, 150)
        #expect(g.feed(grid, width: 1280, height: 800) == [45, 50, 1160, 705])
        #expect(g.boxes == [[45, 50, 5, 5], [1200, 750, 5, 5]])
    }

    @Test func moreThanFourAreasMergeIntoFourBoxesThatCoverEveryChange() {
        var g = gate()
        var grid = blank
        let cells = [(5, 5), (60, 5), (120, 5), (180, 5), (240, 5), (5, 150), (240, 150)]
        for (c, r) in cells { touch(&grid, c, r) }
        _ = g.feed(grid, width: 1280, height: 800)
        #expect(g.boxes.count == 4)
        for (c, r) in cells {
            let x = c * 5, y = r * 5
            #expect(g.boxes.contains { x >= $0[0] && x + 5 <= $0[0] + $0[2] && y >= $0[1] && y + 5 <= $0[1] + $0[3] })
        }
    }
}
