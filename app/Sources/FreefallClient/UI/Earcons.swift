import AppKit

/// Sounds that are never speech. The rising pair says a question is waiting for his click; it approves nothing.
enum Earcons {
    private static let rising = NSSound(data: wav([(660, 0.12), (880, 0.2)]))

    static func chime() {
        rising?.stop()
        rising?.play()
    }

    /// 16-bit mono PCM, one sine note after another, each faded in and out so it never clicks.
    static func wav(_ notes: [(hz: Double, seconds: Double)], rate: Double = 22050) -> Data {
        var samples = Data()
        for note in notes {
            let n = Int(note.seconds * rate)
            for i in 0..<n {
                let fade = min(1, Double(min(i, n - i)) / (0.01 * rate))
                var v = Int16(0.25 * fade * sin(2 * .pi * note.hz * Double(i) / rate) * Double(Int16.max)).littleEndian
                samples.append(Data(bytes: &v, count: 2))
            }
        }
        func le<T: FixedWidthInteger>(_ x: T) -> Data { withUnsafeBytes(of: x.littleEndian) { Data($0) } }
        var out = Data("RIFF".utf8) + le(UInt32(36 + samples.count)) + Data("WAVEfmt ".utf8) + le(UInt32(16)) + le(UInt16(1)) + le(UInt16(1))
        out += le(UInt32(rate)) + le(UInt32(rate) * 2) + le(UInt16(2)) + le(UInt16(16)) + Data("data".utf8) + le(UInt32(samples.count))
        return out + samples
    }
}
