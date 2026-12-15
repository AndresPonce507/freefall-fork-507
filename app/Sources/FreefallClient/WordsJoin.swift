import CoreGraphics
import FreefallCore

/// What is kept of the words sent in one table, so `press #n` on a word can click it.
struct WordTable {
    /// The newest frame sent before the picture was taken: a later frame that changed near a word makes the word old.
    var seq: UInt32
    var mapping: Mapping
    var pid: pid_t
    var words: [Int: AXElementInfo]
}

/// Where a word is: the middle of its box in the pixels of `mapping`'s frames, and the app it was read in.
struct WordTarget {
    var seq: UInt32
    var mapping: Mapping
    var pid: pid_t
    var x: Int
    var y: Int
    /// Where the word's middle and the middle of each side are, in global points.
    var probes: [CGPoint]
}

/// The app's own list as it stood when its words were asked for, and the picture they were read from.
struct WordsAsk {
    var entries: [ElementEntry<AXNode>]
    var mapping: Mapping
    var app: FrontContext.App?
    var seq: UInt32?
    var image: CGImage?
}

enum WordsJoin {
    /// The middle of a word and of each side of its box, in global points.
    static func probes(_ w: AXElementInfo, _ m: Mapping) -> [CGPoint] {
        let (x, y, h) = (Double(w.x), Double(w.y), Double(w.h))
        return [(0.5, 0.5), (0.1, 0.5), (0.9, 0.5), (0.5, 0.2), (0.5, 0.8)].map {
            let g = m.toGlobal(x + Double(w.w) * $0.0, y + h * $0.1)
            return CGPoint(x: g.x, y: g.y)
        }
    }

    /// The word is wholly on a window of its app: another app's window, a system layer or a sheet of another process over
    /// any of its points means it may not be what it seems.
    static func onWindow(_ points: [CGPoint], of pid: pid_t, _ owner: (CGPoint) -> PointOwner) -> Bool {
        points.allSatisfy { owner($0) == .app(pid) }
    }

    /// The words numbered after the app's own elements (which keep their numbers), each marked as read, as many as fit
    /// in a table.
    static func numbered(_ found: [AXElementInfo], after own: [AXElementInfo], limit: Int = ElementOrdering.defaultLimit) -> [AXElementInfo] {
        let first = (own.compactMap(\.n).max() ?? 0) + 1
        return found.prefix(max(0, limit - own.count)).enumerated().map { i, word in
            var w = word
            w.n = first + i
            w.read = true
            return w
        }
    }
}
