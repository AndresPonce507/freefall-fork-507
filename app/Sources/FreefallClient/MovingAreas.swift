import Foundation

/// Areas that kept changing lately. A box that changes again inside one of them is the same motion (a video, a ticker), not news;
/// an area that changed only once (a placeholder, a dialog fading in) is not moving yet.
struct MovingAreas {
    static let keep = 1.0
    /// An area is moving once it has changed across at least this much time.
    static let spread = 0.5
    private var seen: [(ts: Double, box: [Int])] = []

    /// True when the frame changed by more than a caret blinking outside the areas that were already moving, or does not say where.
    mutating func moved(_ f: CapturedFrame) -> Bool {
        seen.removeAll { f.ts - $0.ts > Self.keep }
        guard let boxes = f.changedRects ?? f.changedRect.map({ $0.isEmpty ? [] : [$0] }) else { return true }
        let before = seen.map(\.box).filter { area in
            let times = seen.filter { Self.inside($0.box, area) }.map(\.ts)
            return (times.max() ?? 0) - (times.min() ?? 0) >= Self.spread
        }
        seen += boxes.filter { $0.count == 4 && $0[2] * $0[3] <= f.width * f.height / 2 }.map { (ts: f.ts, box: $0) }
        return boxes.contains { b in b.count != 4 || ((b[2] > FrontContext.blink || b[3] > FrontContext.blink) && !before.contains { Self.inside(b, $0) }) }
    }

    /// `box` lies wholly within `area`; both as [x, y, w, h].
    private static func inside(_ box: [Int], _ area: [Int]) -> Bool {
        box[0] >= area[0] && box[1] >= area[1] && box[0] + box[2] <= area[0] + area[2] && box[1] + box[3] <= area[1] + area[3]
    }
}
