import AVFoundation
import CoreMedia
import Foundation
import os
import Speech

/// Words while he talks, from the Mac's own recogniser: no key, no cloud.
public protocol Ear: AnyObject {
    /// The whole utterance so far; `final` ends it. Both handlers are read once, when `start` is called;
    /// they are called one at a time, in order, and never after `stop()`.
    var onText: ((_ text: String, _ final: Bool) -> Void)? { get set }
    /// The recogniser failed: the words of that utterance are dropped, no text follows, and the ear hears nothing more.
    var onError: ((_ error: Error) -> Void)? { get set }
    /// `hints`: names on screen, to hear them right. Returns when the recogniser is ready.
    func start(hints: [String]) async throws
    /// 24 kHz mono Int16, any size. Kept for up to 4 s while the recogniser is not ready.
    func feed(_ pcm: Data)
    /// End this utterance now and deliver its final text (nothing when nothing was said). The next sound starts a new one.
    func finish() async
    func stop()
}

public enum Ears {
    /// Nil when this Mac is older than macOS 26 or the language is not installed. Never downloads.
    /// `onDropped` is called (off the main thread) when a sentence is dropped because the recogniser was guessing.
    public static func make(locale: Locale, onDropped: (() -> Void)? = nil) async -> Ear? {
        guard #available(macOS 26.0, *), let supported = await DictationTranscriber.supportedLocale(equivalentTo: locale) else { return nil }
        let installed = await DictationTranscriber.installedLocales
        guard let id = installedMatch(supported.identifier(.bcp47), in: installed.map { $0.identifier(.bcp47) }),
            let chosen = installed.first(where: { $0.identifier(.bcp47) == id })
        else { return nil }
        return AppleEar(locale: chosen, onDropped: onDropped)
    }
}

extension Ears {
    /// The installed dictation to use for `wanted`: itself, else another installed region of the same language (es-MX wanted, es-CL installed).
    static func installedMatch(_ wanted: String, in installed: [String]) -> String? {
        if installed.contains(wanted) { return wanted }
        let language = wanted.prefix { $0 != "-" }
        return installed.sorted().first { $0.prefix { $0 != "-" } == language }
    }

    /// The language the ear listens in: his choice in Settings (a language code), else the Mac's own.
    public static func locale(_ chosen: String?) -> Locale { chosen.flatMap { $0.isEmpty ? nil : Locale(identifier: $0) } ?? .current }

    /// The key his language is kept under in the app's settings.
    public static let languageKey = "earLanguage"
    /// Said when a sentence is dropped because the recogniser was guessing (usually another language).
    public static let otherLanguage = "I heard another language"

    /// One sentence when a language of his could be heard but its dictation is not installed here; nil when none is missing.
    public static func notice(_ preferred: [String]) async -> String? {
        guard #available(macOS 26.0, *) else { return nil }
        let installed = await DictationTranscriber.installedLocales.map { $0.identifier(.bcp47) }
        var hears: [String] = [], missing: [String] = []
        for id in preferred {
            guard let found = await DictationTranscriber.supportedLocale(equivalentTo: Locale(identifier: id)) else { continue }
            let name = Locale(identifier: "en_US").localizedString(forLanguageCode: found.language.languageCode?.identifier ?? "") ?? id
            if installed.contains(found.identifier(.bcp47)) { hears.append(name) } else { missing.append(name) }
        }
        return sentence(hears: Array(Set(hears)).sorted(), missing: Array(Set(missing).subtracting(hears)).sorted())
    }

    /// What the end of a live session counts as: its own error, or "ended by itself" when it gave none and the end was not asked for.
    static func endFailure(_ error: Error?, asked: Bool) -> Error? { error ?? (asked ? nil : EarEnded()) }

    static func sentence(hears: [String], missing: [String]) -> String? {
        guard !missing.isEmpty else { return nil }
        let hearing = hears.isEmpty ? "" : "Freefall hears \(hears.joined(separator: " and ")) only. "
        return hearing + "To speak \(missing.joined(separator: " and ")), add \(missing.count == 1 ? "it" : "them") in System Settings > Keyboard > Dictation."
    }
}

struct EarEnded: Error {}

typealias Words = [(text: String, start: Double, end: Double, confidence: Double?)]

/// One live recogniser session: audio in, words out through the two closures it was opened with.
protocol Recognizing: AnyObject {
    func feed(_ pcm: Data)
    func finish() async
    func finalize(through time: Double)
    func cancel()
}

/// Opens one session; the real one starts the Mac's recogniser.
typealias SessionOpener = (Locale, [String], @escaping (Recognizing, Words, Bool) -> Void, @escaping (Recognizing, Error?) -> Void) async throws -> Recognizing

/// One recogniser session per utterance. At a quiet end the next session is given again the sound that
/// came after the last word delivered, so the first words of the next command are never lost.
@available(macOS 26.0, *)
final class AppleEar: Ear, @unchecked Sendable {
    /// Sound kept for the next session: the longest wait for a word, plus 3 s for the recogniser's lag, the settle and the next session opening.
    private static let keepBytes = Int((UtteranceText.openWait + 3) * 24_000) * 2
    /// Below this middle confidence over the whole sentence the recogniser is guessing (another language heard as English).
    static let minConfidence = 0.6
    /// A quiet end waits this long, at most, for its session to settle the last words and tell their confidence.
    static let settleSeconds = 0.15
    var onText: ((String, Bool) -> Void)?
    var onError: ((Error) -> Void)?
    private var sink: (text: ((String, Bool) -> Void)?, error: ((Error) -> Void)?) = (nil, nil)
    /// Every handler call runs here, queued under the lock, so they come in the order things happened.
    private let out = DispatchQueue(label: "freefall.ear")
    private let locale: Locale
    private let lock = NSLock()
    private var hints: [String] = []
    private var session: Recognizing?
    private var pending = Data()
    private var odd = Data()
    private var utterance = UtteranceText()
    private var timer: DispatchWorkItem?
    private var rotation: Task<Void, Never>?
    private var lastEnd = 0.0
    /// The newest sound the live session was given, and how many bytes it was given in all.
    private var recent = Data()
    private var fed = 0
    /// The confidence of each settled word of the utterance so far (a guess carries none).
    private var scores: [Double] = []
    /// An utterance that ended in quiet and waits for its session to settle its last words.
    private var held: (session: Recognizing, text: String, scores: [Double])?
    /// No session and none being opened: the next sound opens one. False after a failure, when the ear is spent.
    private var idle = false
    private var stopped = false
    /// `finish()` is ending the live session on purpose.
    private var finishing = false
    /// His sound against the recogniser's lag, and when the newest words arrived (the same clock). Both under `lock`:
    /// `feed` (the caller's thread), `heard` (the recogniser's) and `quietEnded` (queue `out`) all take it first.
    private var sound = SoundHold()
    private var changed = 0.0
    private var note = HoldNote()
    private static let log = Logger(subsystem: "ai.freefall.app", category: "ear")

    private let onDropped: (() -> Void)?
    private let opener: SessionOpener

    init(locale: Locale, onDropped: (() -> Void)? = nil,
         opener: @escaping SessionOpener = { try await RecognitionSession.open(locale: $0, hints: $1, onResult: $2, onEnd: $3) }) {
        self.locale = locale
        self.onDropped = onDropped
        self.opener = opener
    }

    func start(hints: [String]) async throws {
        lock.withLock { self.hints = hints; stopped = false; idle = false; sink = (onText, onError) }
        try await open()
    }

    func feed(_ pcm: Data) {
        lock.withLock {
            guard !stopped else { return }
            var data = odd + pcm
            odd = data.suffix(data.count % 2)
            data = data.dropLast(data.count % 2)
            data.withUnsafeBytes { sound.hear($0, at: ProcessInfo.processInfo.systemUptime) }
            if let session { return give(session, data) }
            pending = (pending + data).suffix(Self.keepBytes)
            if idle { idle = false; reopen() }
        }
    }

    func finish() async {
        await rotation?.value
        let open = lock.withLock { () -> Recognizing? in timer?.cancel(); release(); finishing = true; return session }
        await open?.finish()
        lock.withLock {
            if let text = close(open) { settle(text, Array(scores.dropLast())) }  // the last word may be cut by the press
            scores = []
            note = HoldNote()
            finishing = false
        }
        open?.cancel()
        await withCheckedContinuation { c in out.async { c.resume() } }  // its final text has been handed over
    }

    func stop() {
        let old = lock.withLock { () -> [Recognizing] in
            stopped = true
            timer?.cancel()
            defer { session = nil; held = nil; pending = Data(); odd = Data(); utterance = UtteranceText(); sound = SoundHold(); note = HoldNote() }
            return [session, held?.session].compactMap { $0 }
        }
        old.forEach { $0.cancel() }
    }

    private func open() async throws {
        let hints = lock.withLock { self.hints }
        let s = try await opener(locale, hints, { [weak self] s, words, final in
            self?.heard(s, words, final)
        }, { [weak self] s, error in
            self?.ended(s, error)
        })
        let kept = lock.withLock { () -> Bool in
            guard !stopped else { return false }
            session = s
            lastEnd = 0; recent = Data(); fed = 0; scores = []
            if !pending.isEmpty { give(s, pending); pending = Data() }
            return true
        }
        if !kept { s.cancel() }
    }

    /// Under the lock: open the next session. If that fails the ear is spent: the error goes out and nothing is opened again.
    private func reopen() {
        rotation = Task { [weak self] in
            do { try await self?.open() } catch { self?.lock.withLock { self?.post(nil, false, error) } }
        }
    }

    /// Under the lock: takes the text of `s` if it is still the live session; audio now waits for the next one.
    private func close(_ s: Recognizing?) -> String? {
        guard !stopped, let s, session === s else { return nil }
        session = nil
        idle = true
        return utterance.finish()
    }

    /// Under the lock: queue one call to a handler.
    private func post(_ text: String?, _ final: Bool, _ error: Error? = nil) {
        out.async { [self] in
            guard let sink = lock.withLock({ stopped ? nil : self.sink }) else { return }
            if let text { sink.text?(text, final) }
            if let error { sink.error?(error) }
        }
    }

    private func give(_ s: Recognizing, _ data: Data) {
        s.feed(data)
        fed += data.count
        recent = (recent + data).suffix(Self.keepBytes)
    }

    /// True unless the recogniser was guessing: the middle confidence of the words is low. No confidence: trust it.
    /// A sentence goes out final unless the recogniser was guessing; then he is told instead.
    static func settle(_ text: String, _ scores: [Double], give: (String) -> Void, dropped: () -> Void) {
        if sure(scores) { give(text) } else { dropped() }
    }

    static func sure(_ scores: [Double]) -> Bool {
        let all = scores.sorted()
        return all.isEmpty || all[all.count / 2] >= minConfidence
    }

    /// Under the lock: a sentence goes out final, or he is told it was dropped.
    private func settle(_ text: String, _ scores: [Double]) {
        Self.settle(text, scores, give: { post($0, true) }, dropped: { out.async { [self] in if !lock.withLock({ stopped }) { onDropped?() } } })
    }

    /// Under the lock: give the held utterance as final, unless the recogniser was guessing.
    private func release() {
        guard let h = held else { return }
        held = nil
        settle(h.text, h.scores)
        h.session.cancel()
    }

    private func heard(_ s: Recognizing, _ words: Words, _ final: Bool) {
        lock.withLock {
            guard !stopped else { return }
            if held?.session === s {  // the last words of an utterance that has already ended
                if final { held?.scores += words.compactMap(\.confidence); release() }
                return
            }
            guard session === s else { return }
            let before = utterance.text
            let text = words.map(\.text).joined().trimmingCharacters(in: .whitespaces)
            let moved = max(lastEnd, words.map(\.end).max() ?? 0) - lastEnd
            lastEnd += moved
            if final && text.isEmpty { return }
            if final { scores += words.compactMap(\.confidence) }
            let now = ProcessInfo.processInfo.systemUptime
            let adds = utterance.hear(text, final: final, at: now, audioMoved: moved)
            guard utterance.text != before else { return }
            if adds {
                changed = now
                if let since = note.since { note = HoldNote(seconds: note.seconds + now - since, came: true) }  // the words came while it was held
            }
            arm(after: utterance.wait(at: now))
            post(utterance.text, false)
        }
    }

    /// Under the lock: look again in `seconds`.
    private func arm(after seconds: TimeInterval) {
        timer?.cancel()
        let item = DispatchWorkItem { [weak self] in self?.quietEnded() }
        timer = item
        out.asyncAfter(deadline: .now() + seconds + 0.005, execute: item)
    }

    private func quietEnded() {
        let done = lock.withLock { () -> (Recognizing, Double)? in
            let now = ProcessInfo.processInfo.systemUptime
            guard !stopped, !finishing, let s = session else { return nil }  // finishing: `finish()` takes the words
            if let again = sound.endAt(utterance, changed: changed), again > now {  // his sound came back after the last words: wait for it to stop
                note.since = note.since ?? now
                arm(after: again - now)
                return nil
            }
            guard let text = utterance.endIfQuiet(at: now) else { return nil }
            logHold(now)
            release()
            let before = fed - recent.count  // bytes that fell out of `recent`
            pending = recent.suffix(recent.count - min(max(Int(lastEnd * 24_000) * 2 - before, 0), recent.count))
            session = nil
            idle = true
            held = (s, text, scores)
            scores = []
            out.asyncAfter(deadline: .now() + Self.settleSeconds) { [weak self] in
                self?.lock.withLock { if self?.held?.session === s { self?.release() } }
            }
            return (s, lastEnd)
        }
        if let (s, end) = done { s.finalize(through: end) }
    }

    /// Under the lock, once per utterance that ended in quiet: numbers only, for tuning the floor on his own microphone (`log show`, category ear).
    private func logHold(_ now: TimeInterval) {
        if let since = note.since { note.seconds += now - since }
        let (floor, held, came) = (sound.noise ?? -99, note.seconds, note.came)
        Self.log.notice(
            "floor \(floor, format: .fixed(precision: 1), privacy: .public) dB held \(held > 0, privacy: .public) \(held, format: .fixed(precision: 2), privacy: .public) s words \(came, privacy: .public)"
        )
        note = HoldNote()
    }

    /// The live session failed, or ended by itself: the words of that utterance are dropped, and the ear is spent.
    private func ended(_ s: Recognizing, _ error: Error?) {
        lock.withLock {
            guard session === s, let failure = Ears.endFailure(error, asked: finishing) else { return }
            session = nil
            utterance = UtteranceText()
            post(nil, false, failure)
            s.cancel()
        }
    }
}

/// One analyzer on one stream of audio. Results and the end come back through the two closures.
@available(macOS 26.0, *)
final class RecognitionSession: Recognizing, @unchecked Sendable {
    private static let source = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 24_000, channels: 1, interleaved: true)!
    private let analyzer: SpeechAnalyzer
    private let format: AVAudioFormat
    private let converter: AVAudioConverter
    private let input: AsyncStream<AnalyzerInput>.Continuation
    private var reader: Task<Void, Never>?

    private init(analyzer: SpeechAnalyzer, format: AVAudioFormat, converter: AVAudioConverter, input: AsyncStream<AnalyzerInput>.Continuation) {
        self.analyzer = analyzer; self.format = format; self.converter = converter; self.input = input
    }

    static func open(
        locale: Locale, hints: [String],
        onResult: @escaping (Recognizing, Words, Bool) -> Void,
        onEnd: @escaping (Recognizing, Error?) -> Void
    ) async throws -> RecognitionSession {
        let transcriber = DictationTranscriber(
            locale: locale, contentHints: [], transcriptionOptions: [], reportingOptions: [.volatileResults], attributeOptions: [.audioTimeRange, .transcriptionConfidence])
        let analyzer = SpeechAnalyzer(modules: [transcriber], options: .init(priority: .userInitiated, modelRetention: .processLifetime))
        if !hints.isEmpty {
            let context = AnalysisContext()
            context.contextualStrings[.general] = hints
            try await analyzer.setContext(context)
        }
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]),
            let converter = AVAudioConverter(from: source, to: format)
        else { throw CocoaError(.featureUnsupported) }
        let (stream, input) = AsyncStream.makeStream(of: AnalyzerInput.self)
        try await analyzer.prepareToAnalyze(in: format)
        let s = RecognitionSession(analyzer: analyzer, format: format, converter: converter, input: input)
        s.reader = Task {
            do {
                for try await r in transcriber.results {
                    let words = r.text.runs.map { run in
                        (String(r.text[run.range].characters), run.audioTimeRange?.start.seconds ?? 0, run.audioTimeRange?.end.seconds ?? 0,
                         run.transcriptionConfidence)
                    }
                    onResult(s, words, r.isFinal)
                }
                onEnd(s, nil)
            } catch { onEnd(s, error) }
        }
        try await analyzer.start(inputSequence: stream)
        return s
    }

    func feed(_ pcm: Data) {
        let frames = AVAudioFrameCount(pcm.count / 2)
        guard frames > 0, let inBuf = AVAudioPCMBuffer(pcmFormat: Self.source, frameCapacity: frames),
            let outBuf = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(Double(frames) * format.sampleRate / 24_000) + 64)
        else { return }
        inBuf.frameLength = frames
        pcm.withUnsafeBytes { _ = memcpy(inBuf.int16ChannelData![0], $0.baseAddress!, Int(frames) * 2) }
        var fed = false
        converter.convert(to: outBuf, error: nil) { _, status in
            if fed { status.pointee = .noDataNow; return nil }
            fed = true; status.pointee = .haveData
            return inBuf
        }
        input.yield(AnalyzerInput(buffer: outBuf))
    }

    /// Ends the audio and waits for the last words.
    func finish() async {
        input.finish()
        try? await analyzer.finalizeAndFinishThroughEndOfInput()
        await reader?.value
    }

    /// Settle everything the recogniser heard up to `time` (seconds of audio).
    func finalize(through time: Double) {
        Task { [analyzer] in try? await analyzer.finalize(through: CMTime(seconds: time, preferredTimescale: 1000)) }
    }

    func cancel() {
        input.finish()
        reader?.cancel()
        Task { [analyzer] in await analyzer.cancelAndFinishNow() }
    }
}

/// What the end rule did with one utterance: when a hold began, the seconds held in all, and whether words came after one.
struct HoldNote {
    var since: TimeInterval?
    var seconds = 0.0
    var came = false
}

/// His sound against the recogniser's lag: its text runs about 0.6 s behind his voice, so a pause is only a pause when no
/// voice came back after the last words. Pure; its one owner calls it under one lock, and nothing is allocated per sample.
/// Voice-like: 12 dB over a floor for two 40 ms chunks in a row. The floor drops at once and climbs 1.5 dB a second.
struct SoundHold {
    static let over = 12.0, rise = 1.5, quietest = -52.0, lowest = -60.0
    static let chunk = 0.04, release = 0.2, extra = 1.0, gap = 0.5
    /// The floor in dB; nil until the first chunk.
    private(set) var noise: Double?
    private var lastVoice = -Double.infinity
    private var lastEnd = -Double.infinity
    private var sum = 0.0, frames = 0, streak = 0

    /// 16-bit (or `float`) little-endian samples, any rate, any channels, `now` = when the last one arrived.
    mutating func hear(_ raw: UnsafeRawBufferPointer, float: Bool = false, rate: Double = 24_000, channels: Int = 1, at now: TimeInterval) {
        guard rate > 0, channels > 0 else { return }
        let size = max(1, Int(rate * Self.chunk)), total = raw.count / (float ? 4 : 2) / channels
        for frame in 0..<total {
            var power = 0.0
            for c in 0..<channels {
                let v = Self.sample(raw, frame * channels + c, float)
                power += v * v
            }
            sum += power / Double(channels)
            frames += 1
            guard frames == size else { continue }
            chunkDone(sum / Double(size), seconds: Double(size) / rate, at: now - Double(total - frame - 1) / rate)
            sum = 0
            frames = 0
        }
    }

    private static func sample(_ raw: UnsafeRawBufferPointer, _ i: Int, _ float: Bool) -> Double {
        float ? Double(raw.loadUnaligned(fromByteOffset: i * 4, as: Float.self)) : Double(raw.loadUnaligned(fromByteOffset: i * 2, as: Int16.self)) / 32768
    }

    private mutating func chunkDone(_ power: Double, seconds: Double, at end: TimeInterval) {
        guard power.isFinite else { return }
        let db = max(10 * log10(power + 1e-12), -120)
        if end - lastEnd > Self.gap { streak = 0 }  // sound was left out (Freefall speaking): two chunks in a row means in a row
        lastEnd = end
        streak = db > Self.quietest && db > (noise ?? db) + Self.over ? streak + 1 : 0
        if streak >= 2 { lastVoice = end }
        noise = max(Self.lowest, min(db, (noise ?? db) + Self.rise * seconds))
    }

    /// Nil: end now, as today. Otherwise voice-like sound came after the last words (`changed`): look again then. That is
    /// 0.2 s after the sound stops, and never past the wait plus 1.0 s. A whole stop phrase never waits.
    func endAt(_ u: UtteranceText, changed: TimeInterval) -> TimeInterval? {
        guard lastVoice > changed, !UtteranceText.isStop(u.text) else { return nil }
        return min(lastVoice + Self.release, changed + u.quiet + Self.extra)
    }
}
