import CoreGraphics
import CoreText
import FreefallCore
import Foundation
import Testing
@testable import FreefallClient

@Suite struct ScreenWordsTests {
    /// 800x500 points at (100, 50) on the screen, shown 1:1 in the frame.
    static let mapping = Mapping(shotW: 800, shotH: 500, display: DisplayGeometry(id: 1, x: 100, y: 50, widthPt: 800, heightPt: 500, scale: 2))

    /// A picture drawn in memory at `scale` pixels to the point; texts are (words, x, y from the top, in points).
    static func picture(scale: Int, dark: Bool, _ texts: [(String, Double, Double)]) -> CGImage {
        let w = 800 * scale, h = 500 * scale
        let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        ctx.setFillColor(CGColor(gray: dark ? 0.1 : 1, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
        ctx.scaleBy(x: CGFloat(scale), y: CGFloat(scale))
        let font = CTFontCreateWithName("Helvetica" as CFString, 16, nil)
        for (text, x, y) in texts {
            let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: CGColor(gray: dark ? 1 : 0, alpha: 1)]
            ctx.textPosition = CGPoint(x: x, y: 500 - y - 16)
            CTLineDraw(CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: attrs)), ctx)
        }
        return ctx.makeImage()!
    }

    static func line(_ text: String, _ x: Double, _ y: Double, _ w: Double) -> ScreenWords.Line {
        ScreenWords.Line(text: text, rect: CGRect(x: 100 + x, y: 50 + y, width: w, height: 14))
    }

    @Test func wordsOfADrawnPictureComeBackWithTextAndPlace() throws {
        // White on dark, at twice the size of its points, in a window that is not at the screen's corner.
        let image = Self.picture(scale: 2, dark: true, [("Continue", 100, 80), ("Cancelar", 500, 400)])
        let found = ScreenWords.read(image, mapping: Self.mapping, listed: [])
        let go = try #require(found.first { $0.title == "Continue" })
        #expect(go.role == "AXStaticText")
        #expect(CGRect(x: go.x, y: go.y, width: go.w, height: go.h).contains(CGPoint(x: 120, y: 88)))
        let stop = try #require(found.first { $0.title == "Cancelar" })
        #expect(CGRect(x: stop.x, y: stop.y, width: stop.w, height: stop.h).contains(CGPoint(x: 520, y: 408)))
        #expect(ScreenWords.read(Self.picture(scale: 2, dark: false, []), mapping: Self.mapping, listed: []).isEmpty)
    }

    @Test func wordsOnOneLineJoinAndColumnsStayApartAndDotsAreLeftOut() {
        let lines = [Self.line("Send", 100, 100, 40), Self.line("message", 144, 100, 60), Self.line("Price", 400, 100, 40),
                     Self.line("••••••", 220, 100, 50), Self.line("oooooooo", 280, 100, 60), Self.line("A", 20, 300, 8)]
        let found = ScreenWords.elements(from: lines, mapping: Self.mapping, listed: [])
        #expect(Set(found.compactMap(\.title)) == ["Send message", "Price"])
    }

    @Test func aWordTheListAlreadyCoversIsNotAddedTwice() {
        let button = AXElementInfo(role: "AXButton", title: "Continue", x: 95, y: 95, w: 80, h: 24)
        let field = AXElementInfo(role: "AXTextField", title: "Búsqueda", x: 300, y: 300, w: 200, h: 24)
        let lines = [Self.line("Continue", 100, 100, 70), Self.line("Busqueda", 300, 300, 70), Self.line("Cancel", 100, 400, 50)]
        let found = ScreenWords.elements(from: lines, mapping: Self.mapping, listed: [button, field])
        #expect(found.compactMap(\.title) == ["Cancel"])
    }

    @Test func nothingIsReadWhileTheAppGivesAGoodList() {
        let good = (0..<9).map { AXElementInfo(role: "AXButton", title: "Item \($0)", x: 10, y: 50 * $0, w: 80, h: 20) }
        let thin = [AXElementInfo(role: "AXButton", title: "Menu", x: 10, y: 10, w: 40, h: 20)]
        let reads = Counter(), done = DispatchSemaphore(value: 0)
        let reader = ScreenWordsReader(read: { _, _ in reads.add(); return [] }, deliver: { _, _ in done.signal() })
        let pic = ScreenWordsReader.Picture(image: Self.picture(scale: 1, dark: false, []), mapping: Self.mapping)
        reader.offer(pic, listed: good, settled: true)
        reader.offer(pic, listed: thin, settled: false)
        #expect(reads.count == 0)
        reader.offer(pic, listed: thin, settled: true)
        #expect(done.wait(timeout: .now() + 5) == .success)
        #expect(reads.count == 1)
    }

    final class Counter: @unchecked Sendable {
        private let lock = NSLock()
        private var n = 0
        var count: Int { lock.lock(); defer { lock.unlock() }; return n }
        func add() { lock.lock(); n += 1; lock.unlock() }
    }
}
