import CoreGraphics
import Foundation

/// Cheap change detection for screen frames: a dense 256 x 160 luma sample
/// grid per frame (one point every ~5 px of a 1280 px frame); a frame counts
/// as changed when any point moves by more than `threshold`. Returns the
/// changed region in frame pixels. Pure, unit tested. When the drawn pointer
/// moved, differences around its old and new spot are not a change.
///
/// The grid used to be 32 x 20 with four points per cell, which missed small
/// changes such as a few typed characters or a label update. ScreenCaptureKit
/// then stops delivering frames for the idle screen, so the brain planned and
/// verified on a frame from before the action until something else moved.
public struct FrameGate {
    public static let cols = 256, rows = 160
    public static let maxBoxes = 4
    public var threshold: Int
    public private(set) var last: [UInt8]?
    private var lastPointer: CGPoint?
    private var seenPointer: CGPoint?  // pointer in the frame fed just before
    public private(set) var boxes: [[Int]] = []

    public init(threshold: Int = 6) { self.threshold = threshold }

    /// Sample a luma grid from 32-bit BGRA (or RGBA) pixels.
    public static func grid(bytes: UnsafeRawPointer, width: Int, height: Int, bytesPerRow: Int) -> [UInt8] {
        var out = [UInt8](repeating: 0, count: cols * rows)
        let p = bytes.assumingMemoryBound(to: UInt8.self)
        // Sample at cell centers so a cell's point is not always its first pixel.
        let xs = (0..<cols).map { min(width - 1, ($0 * width + width / 2) / cols) * 4 }
        for r in 0..<rows {
            let row = p + min(height - 1, (r * height + height / 2) / rows) * bytesPerRow
            for c in 0..<cols {
                let o = xs[c]
                out[r * cols + c] = UInt8((Int(row[o]) * 29 + Int(row[o + 1]) * 150 + Int(row[o + 2]) * 77) >> 8)
            }
        }
        return out
    }

    /// Feed a grid (and the pointer in frame pixels, when it is on the frame); returns nil when
    /// unchanged, else the changed rect `[x, y, w, h]` in a `width` x `height` frame. `boxes` then
    /// holds up to `maxBoxes` rects that cover every change, so a clock and a caret far apart are not one big area.
    public mutating func feed(_ grid: [UInt8], width: Int, height: Int, pointer: CGPoint? = nil) -> [Int]? {
        let moving = pointer != seenPointer
        seenPointer = pointer
        guard let prev = last, prev.count == grid.count else {
            last = grid
            lastPointer = pointer
            boxes = [[0, 0, width, height]]
            return boxes[0]
        }
        let skip = moving ? Self.pointerCells(lastPointer, pointer, width: width, height: height) : []
        let hidden = { (i: Int) in skip.contains { $0.c.contains(i % Self.cols) && $0.r.contains(i / Self.cols) } }
        let hits = (0..<grid.count).filter { abs(Int(grid[$0]) - Int(prev[$0])) > threshold && !hidden($0) }
        guard !hits.isEmpty else { boxes = []; return nil }
        // Keep the baseline until a change is reported so successive small
        // updates can accumulate instead of disappearing into heartbeats.
        // Cells under the moving pointer keep their old value, so a real change there shows once it moves on.
        last = skip.isEmpty ? grid : grid.indices.map { hidden($0) ? prev[$0] : grid[$0] }
        lastPointer = pointer
        let found = Self.clusters(of: hits)
        let cw = Double(width) / Double(Self.cols), rh = Double(height) / Double(Self.rows)
        boxes = Self.capped(found).map { $0.rect(cw, rh) }
        return found.dropFirst().reduce(found[0]) { $0.merged(with: $1) }.rect(cw, rh)
    }

    /// An inclusive block of grid cells.
    private struct Box {
        var c0: Int, r0: Int, c1: Int, r1: Int
        var area: Int { (c1 - c0 + 1) * (r1 - r0 + 1) }
        func merged(with o: Box) -> Box { Box(c0: min(c0, o.c0), r0: min(r0, o.r0), c1: max(c1, o.c1), r1: max(r1, o.r1)) }
        func rect(_ cw: Double, _ rh: Double) -> [Int] {
            let x = Int(Double(c0) * cw), y = Int(Double(r0) * rh)
            return [x, y, Int(Double(c1 + 1) * cw) - x, Int(Double(r1 + 1) * rh) - y]
        }
    }

    /// Groups changed cells (grid indexes) that lie within 2 cells of each other, one box per group.
    private static func clusters(of hits: [Int]) -> [Box] {
        var open = Set(hits), out: [Box] = []
        for start in hits where open.remove(start) != nil {
            var box = Box(c0: start % cols, r0: start / cols, c1: start % cols, r1: start / cols)
            var todo = [start]
            while let i = todo.popLast() {
                let c = i % cols, r = i / cols
                box = box.merged(with: Box(c0: c, r0: r, c1: c, r1: r))
                for dr in -2...2 { for dc in -2...2 where c + dc >= 0 && c + dc < cols {
                    let j = (r + dr) * cols + c + dc
                    if open.remove(j) != nil { todo.append(j) }
                } }
            }
            out.append(box)
        }
        return out
    }

    /// Joins boxes, cheapest growth first, until at most `maxBoxes` are left. Many scattered groups are one box: cheap and still covers every change.
    private static func capped(_ found: [Box]) -> [Box] {
        var boxes = found
        if boxes.count > 32 { return [boxes.dropFirst().reduce(boxes[0]) { $0.merged(with: $1) }] }
        while boxes.count > maxBoxes {
            var best = (i: 0, j: 1, growth: Int.max)
            for i in boxes.indices { for j in boxes.indices where j > i {
                let growth = boxes[i].merged(with: boxes[j]).area - boxes[i].area - boxes[j].area
                if growth < best.growth { best = (i, j, growth) }
            } }
            boxes[best.i] = boxes[best.i].merged(with: boxes[best.j])
            boxes.remove(at: best.j)
        }
        return boxes
    }

    /// Grid cells around the old and new pointer spots, while the pointer is moving (a pointer that stopped hides nothing).
    private static func pointerCells(_ old: CGPoint?, _ new: CGPoint?, width: Int, height: Int) -> [(c: ClosedRange<Int>, r: ClosedRange<Int>)] {
        guard let old, let new, old != new else { return [] }
        func cells(_ lo: Double, _ hi: Double, _ n: Int, _ size: Int) -> ClosedRange<Int> {
            max(0, min(n - 1, Int(lo) * n / size))...max(0, min(n - 1, Int(hi) * n / size))
        }
        return [old, new].map { p in
            (cells(p.x - 20, p.x + 44, cols, width), cells(p.y - 20, p.y + 44, rows, height))
        }
    }

    public mutating func reset() {
        last = nil
        lastPointer = nil
        seenPointer = nil
        boxes = []
    }
}
