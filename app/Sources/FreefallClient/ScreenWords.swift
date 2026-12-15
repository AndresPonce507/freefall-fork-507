import CoreGraphics
import Foundation
import FreefallCore
import Vision

/// The words on the screen, read from the picture itself with Apple's text recognition at its fast level
/// (about 50 ms for a 1440x900 window at twice the size, once warm). Used when the app's own element list
/// is too thin to trust, so "click Continue" works with no model and no picture sent.
///
/// Words come back as `AXStaticText` elements with the text unchanged as the title, in the same
/// frame pixels as the rest of the list, so the guard judges them by their text like any other element.
public enum ScreenWords {
    static let limit = 120
    static let goodList = 8
    static let spread = 0.4
    /// Twin of `ACTIONABLE` in src/freefall/elements.py.
    static let actionable: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXMenuItem", "AXMenuButton", "AXPopUpButton", "AXLink",
        "AXDisclosureTriangle", "AXTab", "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXCell", "AXRow",
        "AXSlider", "AXIncrementor", "AXColorWell",
    ]

    /// A line of text and its box in screen points (top-left origin).
    struct Line: Equatable {
        var text: String
        var rect: CGRect
    }

    /// Twin of `wants_image` in src/freefall/brain/settle.py: enough named, enabled, actionable elements, spread
    /// down the frame, mean the app's own list can be trusted and nothing needs reading.
    public static func isRich(_ listed: [AXElementInfo], frameHeight: Int) -> Bool {
        let ys = listed.filter { actionable.contains($0.role) && $0.enabled != false && !name($0).isEmpty }.map { $0.y + $0.h / 2 }
        guard let lo = ys.min(), let hi = ys.max() else { return false }
        return ys.count >= goodList && Double(hi - lo) >= spread * Double(frameHeight)
    }

    /// The words in `image`, which shows `mapping.display`, as elements; none that `listed` already covers.
    public static func read(_ image: CGImage, mapping: Mapping, listed: [AXElementInfo]) -> [AXElementInfo] {
        elements(from: recognize(image, in: mapping.display), mapping: mapping, listed: listed)
    }

    static func recognize(_ image: CGImage, in area: DisplayGeometry) -> [Line] {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .fast
        request.usesLanguageCorrection = false
        request.recognitionLanguages = ["en-US", "es-ES"]
        guard (try? VNImageRequestHandler(cgImage: image).perform([request])) != nil else { return [] }
        return (request.results ?? []).compactMap { o in
            guard let text = o.topCandidates(1).first?.string else { return nil }
            let b = o.boundingBox  // 0...1 of the picture, origin bottom left: the same at any pixel density
            return Line(text: text, rect: CGRect(x: area.x + b.minX * area.widthPt, y: area.y + (1 - b.maxY) * area.heightPt,
                                                 width: b.width * area.widthPt, height: b.height * area.heightPt))
        }
    }

    /// At most `limit` elements, biggest and most central first, each at least two letters or digits.
    static func elements(from lines: [Line], mapping: Mapping, listed: [AXElementInfo]) -> [AXElementInfo] {
        let d = mapping.display
        let middle = CGPoint(x: d.x + d.widthPt / 2, y: d.y + d.heightPt / 2)
        let reach = hypot(d.widthPt, d.heightPt) / 2
        func weight(_ l: Line) -> Double {
            l.rect.width * l.rect.height * (1 - 0.5 * min(1, hypot(l.rect.midX - middle.x, l.rect.midY - middle.y) / reach))
        }
        let words = merged(lines.filter { !isDots($0.text) }).filter { alphanumerics($0.text) >= 2 }
            .sorted { (weight($0), $1.rect.minY, $1.rect.minX) > (weight($1), $0.rect.minY, $0.rect.minX) }
        let known = listed.map { (rect: CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h), names: names($0)) }
        return Array(words.compactMap { info($0, mapping: mapping) }.filter { !covered($0, by: known) }.prefix(limit))
    }

    /// Pieces on one line that sit within a line height of each other become one line; another column stays apart.
    static func merged(_ lines: [Line]) -> [Line] {
        var out: [Line] = []
        for b in lines.sorted(by: { $0.rect.minX < $1.rect.minX }) {
            guard let i = out.lastIndex(where: { sameLine($0.rect, b.rect) }) else { out.append(b); continue }
            out[i] = Line(text: out[i].text + " " + b.text, rect: out[i].rect.union(b.rect))
        }
        return out
    }

    private static func sameLine(_ a: CGRect, _ b: CGRect) -> Bool {
        let shared = min(a.maxY, b.maxY) - max(a.minY, b.minY)
        return shared >= 0.5 * min(a.height, b.height) && b.minX - a.maxX <= max(a.height, b.height)
    }

    /// Password dots (or the `o`s and `*`s they are read as) and stray marks say nothing.
    static func isDots(_ text: String) -> Bool {
        let t = text.filter { !$0.isWhitespace }
        return alphanumerics(t) == 0 || (t.count >= 4 && Set(t).count == 1)
    }

    private static func alphanumerics(_ text: String) -> Int { text.filter { $0.isLetter || $0.isNumber }.count }

    private static func info(_ l: Line, mapping m: Mapping) -> AXElementInfo? {
        let d = m.display
        guard let p0 = m.toShot(max(l.rect.minX, d.x), max(l.rect.minY, d.y)),
              let p1 = m.toShot(min(l.rect.maxX, d.x + d.widthPt - 0.5), min(l.rect.maxY, d.y + d.heightPt - 0.5))
        else { return nil }
        return AXElementInfo(role: "AXStaticText", title: l.text, x: p0.x, y: p0.y, w: max(1, p1.x - p0.x), h: max(1, p1.y - p0.y))
    }

    private static func name(_ e: AXElementInfo) -> String {
        [e.title, e.label, e.placeholder, e.id].lazy.compactMap { $0?.trimmingCharacters(in: .whitespaces) }.first { !$0.isEmpty } ?? ""
    }

    private static func names(_ e: AXElementInfo) -> [String] {
        [e.title, e.label, e.placeholder, e.value].compactMap { $0.map(fold) }.filter { $0.count >= 2 }
    }

    private static func fold(_ s: String) -> String {
        s.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil).trimmingCharacters(in: .whitespaces)
    }

    /// The list already has this word: an element in the same place whose own text holds it, or is held by it.
    private static func covered(_ w: AXElementInfo, by known: [(rect: CGRect, names: [String])]) -> Bool {
        let word = fold(w.title ?? "")
        let box = CGRect(x: w.x, y: w.y, width: w.w, height: w.h)
        return known.contains { e in
            let shared = e.rect.intersection(box)
            let overlap = shared.isNull ? 0 : shared.width * shared.height
            return overlap >= 0.5 * min(box.width * box.height, e.rect.width * e.rect.height)
                && e.names.contains { $0.contains(word) || word.contains($0) }
        }
    }
}

/// Reads one picture at a time, off the main thread. A picture that arrives while a read runs waits in one
/// slot and a newer one replaces it; a read that a newer picture has overtaken is dropped, so the newest wins.
public final class ScreenWordsReader: @unchecked Sendable {
    public struct Picture: @unchecked Sendable {
        public var image: CGImage
        public var mapping: Mapping
        public init(image: CGImage, mapping: Mapping) {
            self.image = image
            self.mapping = mapping
        }
    }

    private let read: (Picture, [AXElementInfo]) -> [AXElementInfo]
    private let isCurrent: (Mapping) -> Bool
    private let deliver: (Picture, [AXElementInfo]) -> Void
    private let lock = NSLock()
    private var running = false
    private var warmed = false
    private var waiting: (Picture, [AXElementInfo])?
    private let queue = DispatchQueue(label: "freefall.screenwords", qos: .userInitiated)

    /// `isCurrent` says whether a picture's window is still where the picture saw it; a read for one that moved is dropped.
    public init(read: @escaping (Picture, [AXElementInfo]) -> [AXElementInfo] = { ScreenWords.read($0.image, mapping: $0.mapping, listed: $1) },
                isCurrent: @escaping (Mapping) -> Bool = { _ in true },
                deliver: @escaping (Picture, [AXElementInfo]) -> Void) {
        self.read = read
        self.isCurrent = isCurrent
        self.deliver = deliver
    }

    /// The first time Freefall is turned on, once: loads the recognizer in the background so the first real read is quick.
    public func warmUp() {
        lock.lock()
        let first = !warmed
        warmed = true
        lock.unlock()
        guard first else { return }
        DispatchQueue.global(qos: .background).async {
            guard let ctx = CGContext(data: nil, width: 64, height: 64, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue),
                  let blank = ctx.makeImage() else { return }
            _ = ScreenWords.recognize(blank, in: DisplayGeometry(id: 0, x: 0, y: 0, widthPt: 64, heightPt: 64, scale: 1))
        }
    }

    /// Offer the newest picture with the app's own list. Nothing is read unless the picture has settled and the list is too thin.
    public func offer(_ picture: Picture, listed: [AXElementInfo], settled: Bool) {
        guard settled, !ScreenWords.isRich(listed, frameHeight: picture.mapping.shotH) else { return }
        lock.lock()
        if running {
            waiting = (picture, listed)
            lock.unlock()
            return
        }
        running = true
        lock.unlock()
        queue.async { [self] in drain(picture, listed) }
    }

    private func drain(_ first: Picture, _ listed: [AXElementInfo]) {
        var job: (Picture, [AXElementInfo])? = (first, listed)
        while let (picture, list) = job {
            let words = read(picture, list)
            lock.lock()
            let overtaken = waiting != nil
            lock.unlock()
            if !overtaken, isCurrent(picture.mapping) { deliver(picture, words) }
            lock.lock()
            job = waiting
            waiting = nil
            running = job != nil
            lock.unlock()
        }
    }
}
