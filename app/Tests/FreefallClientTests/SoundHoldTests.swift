import Foundation
import Testing
@testable import FreefallClient

/// Pure: his sound against the recogniser's lag. The room is -58 dB, the last words arrived at t = 10, the normal wait is 1.1 s (ends 11.1).
@Suite struct SoundHoldTests {
    enum Kind { case tone, noise }
    struct Format { var rate = 24_000.0, channels = 1, float = false }
    static let formats = [Format(), Format(rate: 48_000, channels: 2, float: true)]

    /// Feeds `seconds` of sound at `db`, in 40 ms buffers, ending at `t + seconds`; `t` moves there.
    static func play(_ h: inout SoundHold, _ db: Double, _ seconds: Double, _ t: inout Double, _ f: Format = Format(), _ kind: Kind = .tone) {
        let frames = Int(f.rate * 0.04), amp = pow(10, db / 20) * (kind == .tone ? 2.0.squareRoot() : 3.0.squareRoot())
        var seed: UInt64 = 7
        for _ in 0..<Int((seconds / 0.04).rounded()) {
            var samples = [Double]()
            for i in 0..<frames * f.channels {
                seed = seed &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
                let noise = Double(seed >> 40) / Double(1 << 23) - 1
                samples.append(amp * (kind == .tone ? sin(Double(i / f.channels) * 0.12) : noise))
            }
            t += 0.04
            if f.float { samples.map { Float($0) }.withUnsafeBytes { h.hear($0, float: true, rate: f.rate, channels: f.channels, at: t) } }
            else { samples.map { Int16(max(-32767, min(32767, $0 * 32768))) }.withUnsafeBytes { h.hear($0, rate: f.rate, channels: f.channels, at: t) } }
        }
    }

    static func said(_ text: String = "click the reply button") -> UtteranceText {
        var u = UtteranceText()
        u.hear(text, final: false, at: 10)
        return u
    }

    @Test func silenceAfterTheLastWordsEndsExactlyAsToday() {
        for f in Self.formats {
            var h = SoundHold(), t = 9.0
            Self.play(&h, -58, 2.1, &t, f, .noise)
            #expect(h.endAt(Self.said(), changed: 10) == nil)
        }
        var h = SoundHold(), t = 9.0  // a whole stop phrase never holds, whatever the sound does
        Self.play(&h, -58, 1.0, &t)
        Self.play(&h, -20, 0.4, &t)
        #expect(h.endAt(Self.said("stop"), changed: 10) == nil)
    }

    @Test func aVoiceThatStartsAgainKeepsTheSentenceOpen() throws {
        for f in Self.formats {
            var h = SoundHold(), t = 9.0
            Self.play(&h, -58, 1.9, &t, f, .noise)  // quiet to 10.9
            h.hear(UnsafeRawBufferPointer(start: nil, count: 0), at: t)  // an empty buffer changes nothing
            Self.play(&h, -25, 0.3, &t, f)  // he talks again, still going when the wait runs out
            let until = try #require(h.endAt(Self.said(), changed: 10))
            #expect(until > 11.1)
            #expect(h.endAt(Self.said(), changed: 11.3) == nil)  // new words arrived: back to the plain wait
        }
    }

    @Test func aSoundWithNoWordsIsHeldForAMomentOnly() throws {
        var h = SoundHold(), t = 9.0
        Self.play(&h, -58, 1.9, &t, Format(), .noise)
        Self.play(&h, -25, 0.3, &t)
        let until = try #require(h.endAt(Self.said(), changed: 10))
        #expect(abs(until - 11.4) < 0.05)  // 0.2 s after the sound stops
        Self.play(&h, -25, 3, &t)  // a hum that never stops
        let cap = try #require(h.endAt(Self.said(), changed: 10))
        #expect(abs(cap - 12.1) < 0.001)  // wait + 1.0 s, no more
    }

    @Test func aClickOrASteadyNoiseHoldsNothing() {
        var h = SoundHold(), t = 9.0
        Self.play(&h, -58, 1.9, &t, Format(), .noise)
        Self.play(&h, -10, 0.04, &t)  // one key click
        Self.play(&h, -58, 0.5, &t, Format(), .noise)
        #expect(h.endAt(Self.said(), changed: 10) == nil)
        var fan = SoundHold(), s = 0.0  // a fan that was already running
        Self.play(&fan, -35, 12, &s, Format(), .noise)
        #expect(fan.endAt(Self.said(), changed: 10) == nil)
    }
}
