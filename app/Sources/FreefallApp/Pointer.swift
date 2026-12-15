import AppKit

/// One cursor as the system holds it: every image, its size and tip in points, and its frames.
struct PointerArrow {
    var size: CGSize
    var hotSpot: CGPoint
    var frames: UInt
    var duration: CGFloat
    var images: [CGImage]

    /// The Freefall mark with its tip at 3,3 of 28 points, at 1x, 2x, 4x and 8x.
    static var icon: PointerArrow {
        PointerArrow(size: CGSize(width: 28, height: 28), hotSpot: CGPoint(x: 3, y: 3), frames: 1, duration: 0,
                     images: [1, 2, 4, 8].map(draw))
    }

    static var plain: PointerArrow {  // black, white edge, tip at 5,5: for when the saved original is lost
        let tip: [(CGFloat, CGFloat)] = [(0, 0), (0, 16.6), (3.8, 13), (6.2, 18.6), (8.9, 17.5), (6.5, 12), (11.8, 12)]
        return PointerArrow(size: CGSize(width: 28, height: 40), hotSpot: CGPoint(x: 5, y: 5), frames: 1, duration: 0, images: [1, 2, 4, 8].map { k in
            let c = CGContext(data: nil, width: Int(28 * k), height: Int(40 * k), bitsPerComponent: 8, bytesPerRow: 0,
                              space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            c.concatenate(CGAffineTransform(a: k, b: 0, c: 0, d: -k, tx: 5 * k, ty: 35 * k))
            c.addLines(between: tip.map { CGPoint(x: $0.0, y: $0.1) })
            c.closePath()
            c.setFillColor(.black)
            c.setStrokeColor(.white)
            c.setLineWidth(2.4)
            c.drawPath(using: .fillStroke)
            return c.makeImage()!
        })
    }

    private static func draw(_ k: CGFloat) -> CGImage {
        let px = Int(28 * k)
        let c = CGContext(data: nil, width: px, height: px, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        c.translateBy(x: 0, y: CGFloat(px))
        c.scaleBy(x: k, y: -k)
        c.move(to: CGPoint(x: 3, y: 3))
        c.addLine(to: CGPoint(x: 18.43, y: 7.34))
        c.addArc(center: CGPoint(x: 16, y: 16), radius: 9, startAngle: atan2(7.34 - 16, 18.43 - 16), endAngle: atan2(18.43 - 16, 7.34 - 16), clockwise: false)
        c.closePath()
        c.setFillColor(CGColor(srgbRed: 1, green: 0.384, blue: 0.2, alpha: 1))
        c.setStrokeColor(.white)
        c.setLineWidth(1.6)
        c.drawPath(using: .fillStroke)
        return c.makeImage()!
    }
}

/// Reading and writing the system's registered arrows; tests give a fake, so none touches the real pointer.
struct PointerSystem {
    var read: (String) -> PointerArrow?
    var write: (String, PointerArrow) -> Bool

    /// nil when a function is missing on this Mac.
    static let live: PointerSystem? = {
        typealias Copy = @convention(c) (Int32, UnsafePointer<CChar>, UnsafeMutablePointer<CGSize>, UnsafeMutablePointer<CGPoint>,
                                         UnsafeMutablePointer<UInt>, UnsafeMutablePointer<CGFloat>, UnsafeMutablePointer<Unmanaged<CFArray>?>) -> Int32
        typealias Register = @convention(c) (Int32, UnsafePointer<CChar>, Bool, Bool, CGSize, CGPoint, UInt, CGFloat, CFArray,
                                             UnsafeMutablePointer<Int32>) -> Int32
        let h = dlopen(nil, RTLD_NOW)
        guard let main = dlsym(h, "CGSMainConnectionID"), let copy = dlsym(h, "CGSCopyRegisteredCursorImages"),
              let register = dlsym(h, "CGSRegisterCursorWithImages") else { return nil }
        let cid = unsafeBitCast(main, to: (@convention(c) () -> Int32).self)()
        let read = unsafeBitCast(copy, to: Copy.self), put = unsafeBitCast(register, to: Register.self)
        return PointerSystem(read: { name in
            var size = CGSize.zero, spot = CGPoint.zero, frames: UInt = 0, every: CGFloat = 0, list: Unmanaged<CFArray>?
            guard read(cid, name, &size, &spot, &frames, &every, &list) == 0, let list else { return nil }
            let images = (list.takeRetainedValue() as [CFTypeRef]).filter { CFGetTypeID($0) == CGImage.typeID }.map { unsafeBitCast($0, to: CGImage.self) }
            return images.isEmpty ? nil : PointerArrow(size: size, hotSpot: spot, frames: frames, duration: every, images: images)
        }, write: { name, a in
            var seed: Int32 = 0
            return put(cid, name, true, true, a.size, a.hotSpot, a.frames, a.duration, a.images as CFArray, &seed) == 0
        })
    }()
}

/// While Freefall is on, the Mac's own arrow is the Freefall icon. The change outlives the process and only
/// registering the old images brings the arrow back, so they sit in `file` for as long as the icon is up:
/// a file that exists means what is registered is ours and is never read as the original.
final class Pointer {
    static let names = ["com.apple.coregraphics.Arrow", "com.apple.coregraphics.ArrowS"]
    private struct Saved: Codable {
        var width, height, x, y, every: Double
        var frames: UInt
        var png: [Data]
    }

    private let system: PointerSystem?
    private let file: URL

    init(system: PointerSystem?, file: URL) {
        self.system = system
        self.file = file
    }

    func on() {
        guard let system, !FileManager.default.fileExists(atPath: file.path) else { return }
        let originals = Self.names.compactMap { n in system.read(n).map { (n, $0) } }
        guard originals.count == Self.names.count, !originals.contains(where: { Self.isIcon($0.1) }), save(originals) else { return }
        let icon = PointerArrow.icon
        let done = originals.filter { system.write($0.0, icon) }
        // part way: undo what changed, and drop the file only if every undo worked
        if done.count < originals.count, done.map({ system.write($0.0, $0.1) }).allSatisfy({ $0 }) { try? FileManager.default.removeItem(at: file) }
    }

    /// Puts the saved arrows back and removes the file. An unreadable file is kept. With no file, an icon still up gets the plain arrow.
    func off() {
        guard let system else { return }
        guard FileManager.default.fileExists(atPath: file.path) else {
            for n in Self.names where system.read(n).map(Self.isIcon) == true { _ = system.write(n, .plain) }
            return
        }
        guard let data = try? Data(contentsOf: file), let saved = try? JSONDecoder().decode([String: Saved].self, from: data),
              Set(saved.keys) == Set(Self.names) else { return }
        let back = saved.map { n, s in Self.arrow(s).map { system.write(n, $0) } ?? false }
        if back.allSatisfy({ $0 }) { try? FileManager.default.removeItem(at: file) }
    }

    private static func isIcon(_ a: PointerArrow) -> Bool {
        a.size == CGSize(width: 28, height: 28) && a.hotSpot == CGPoint(x: 3, y: 3) && a.images.map(\.width) == [28, 56, 112, 224]
    }

    private func save(_ arrows: [(String, PointerArrow)]) -> Bool {
        var out: [String: Saved] = [:]
        for (n, a) in arrows {
            let png = a.images.compactMap { NSBitmapImageRep(cgImage: $0).representation(using: .png, properties: [:]) }
            guard png.count == a.images.count else { return false }
            out[n] = Saved(width: a.size.width, height: a.size.height, x: a.hotSpot.x, y: a.hotSpot.y, every: Double(a.duration), frames: a.frames, png: png)
        }
        guard let data = try? JSONEncoder().encode(out) else { return false }
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        return (try? data.write(to: file, options: .atomic)) != nil
    }

    private static func arrow(_ s: Saved) -> PointerArrow? {
        let images = s.png.compactMap { NSBitmapImageRep(data: $0)?.cgImage }
        guard !images.isEmpty, images.count == s.png.count else { return nil }
        return PointerArrow(size: CGSize(width: s.width, height: s.height), hotSpot: CGPoint(x: s.x, y: s.y), frames: s.frames,
                            duration: CGFloat(s.every), images: images)
    }
}
