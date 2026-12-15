import CoreGraphics
import Foundation
import Testing
@testable import FreefallApp

/// A stand-in for the system's cursor table: no test touches the real pointer.
private final class FakeCursors {
    var registered: [String: PointerArrow] = [:]
    var failWrites = false
    var writes = 0
    var system: PointerSystem {
        PointerSystem(read: { [self] in registered[$0] }, write: { [self] n, a in
            guard !failWrites else { return false }
            writes += 1
            registered[n] = a
            return true
        })
    }
}

private func image(_ w: Int, _ h: Int) -> CGImage {
    let c = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    c.setFillColor(CGColor(srgbRed: 0, green: 0, blue: 0, alpha: 1))
    c.fill(CGRect(x: 0, y: 0, width: w, height: h))
    return c.makeImage()!
}

private let names = ["com.apple.coregraphics.Arrow", "com.apple.coregraphics.ArrowS"]

private func original() -> PointerArrow {
    PointerArrow(size: CGSize(width: 28, height: 40), hotSpot: CGPoint(x: 5, y: 5), frames: 1, duration: 0, images: [image(28, 40), image(56, 80)])
}

/// What shows of an arrow: size, tip, frames and each image's pixels.
private func shape(_ a: PointerArrow?) -> [Double] {
    guard let a else { return [] }
    return [a.size.width, a.size.height, a.hotSpot.x, a.hotSpot.y, Double(a.frames), Double(a.duration)]
        + a.images.flatMap { [Double($0.width), Double($0.height)] }
}

private func setup() -> (FakeCursors, URL) {
    let fake = FakeCursors()
    for n in names { fake.registered[n] = original() }
    return (fake, FileManager.default.temporaryDirectory.appendingPathComponent("pointer-\(UUID().uuidString)/arrow.json"))
}

@Test func onPutsTheIconUnderBothNamesAndOffPutsBackExactlyWhatWasThere() {
    let (fake, file) = setup()
    let pointer = Pointer(system: fake.system, file: file)
    pointer.on()
    for n in names {
        #expect(shape(fake.registered[n]) == [28, 28, 3, 3, 1, 0, 28, 28, 56, 56, 112, 112, 224, 224])
    }
    pointer.on()  // a second press changes nothing
    #expect(fake.writes == 2)
    pointer.off()
    for n in names { #expect(shape(fake.registered[n]) == shape(original())) }
    #expect(!FileManager.default.fileExists(atPath: file.path))
}

@Test func aSwapLeftByACrashIsUndoneAtLaunchAndOurOwnIconIsNeverSavedAsTheOriginal() throws {
    let (fake, file) = setup()
    Pointer(system: fake.system, file: file).on()  // the crashed run
    let saved = try Data(contentsOf: file)
    let launch = Pointer(system: fake.system, file: file)
    launch.on()  // ours is registered: must not be read as the original
    #expect(try Data(contentsOf: file) == saved)
    launch.off()  // what launch does first
    for n in names { #expect(shape(fake.registered[n]) == shape(original())) }
    #expect(!FileManager.default.fileExists(atPath: file.path))
}

@Test func aMissingOrFailingCallChangesNothing() {
    let (fake, file) = setup()
    Pointer(system: nil, file: file).on()
    #expect(!FileManager.default.fileExists(atPath: file.path))
    fake.registered[names[1]] = nil  // one arrow cannot be read back
    Pointer(system: fake.system, file: file).on()
    #expect(fake.writes == 0 && !FileManager.default.fileExists(atPath: file.path))
    fake.registered[names[1]] = original()
    fake.failWrites = true
    Pointer(system: fake.system, file: file).on()
    #expect(shape(fake.registered[names[0]]) == shape(original()) && !FileManager.default.fileExists(atPath: file.path))
}

/// Review: the icon is registered and the file is gone (deleted by hand, a cleaner, a failed rollback). on() must not save the icon as the original.
@Test func reviewIconWithoutFileIsNeverSavedAsTheOriginal() throws {
    var reg: [String: PointerArrow] = [:]
    let sys = PointerSystem(read: { reg[$0] }, write: { n, a in reg[n] = a; return true })
    let c = CGContext(data: nil, width: 28, height: 40, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    let orig = PointerArrow(size: CGSize(width: 28, height: 40), hotSpot: CGPoint(x: 5, y: 5), frames: 1, duration: 0, images: [c.makeImage()!])
    for n in Pointer.names { reg[n] = orig }
    let file = FileManager.default.temporaryDirectory.appendingPathComponent("pointer-\(UUID().uuidString)/arrow.json")
    let p = Pointer(system: sys, file: file)
    p.on()
    try FileManager.default.removeItem(at: file)  // gone while the icon is up
    p.on()
    p.off()
    for n in Pointer.names { #expect(reg[n]?.hotSpot == orig.hotSpot, "the icon came back as the 'original'") }
}

/// Review: a file off() cannot decode is deleted, and the icon stays with nothing left to restore it.
@Test func reviewUnreadableFileIsKept() throws {
    var reg: [String: PointerArrow] = [:]
    let sys = PointerSystem(read: { reg[$0] }, write: { n, a in reg[n] = a; return true })
    let file = FileManager.default.temporaryDirectory.appendingPathComponent("pointer-\(UUID().uuidString)/arrow.json")
    try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
    try Data("{\"old-format\":1}".utf8).write(to: file)
    Pointer(system: sys, file: file).off()
    #expect(FileManager.default.fileExists(atPath: file.path))
}
