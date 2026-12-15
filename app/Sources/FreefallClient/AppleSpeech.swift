import AVFoundation
import CoreMedia
import Foundation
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
    public static func make(locale: Locale) async -> Ear? {
        guard #available(macOS 26.0, *), let supported = await DictationTranscriber.supportedLocale(equivalentTo: locale),
            await DictationTranscriber.installedLocales.contains(where: { $0.identifier(.bcp47) == supported.identifier(.bcp47) })
        else { return nil }
        return AppleEar(locale: supported)
    }
}

extension Ears {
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
    private var session: RecognitionSession?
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
    private var held: (session: RecognitionSession, text: String, scores: [Double])?
    /// No session and none being opened: the next sound opens one. False after a failure, when the ear is spent.
    private var idle = false
    private var stopped = false
    /// `finish()` is ending the live session on purpose.
    private var finishing = false

    init(locale: Locale) { self.locale = locale }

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
            if let session { return give(session, data) }
            pending = (pending + data).suffix(Self.keepBytes)
            if idle { idle = false; reopen() }
        }
    }

    func finish() async {
        await rotation?.value
        let open = lock.withLock { () -> RecognitionSession? in release(); finishing = true; return session }
        await open?.finish()
        lock.withLock {
            if let text = close(open), Self.sure(Array(scores.dropLast())) { post(text, true) }  // the last word may be cut by the press
            scores = []
            finishing = false
        }
        open?.cancel()
        await withCheckedContinuation { c in out.async { c.resume() } }  // its final text has been handed over
    }

    func stop() {
        let old = lock.withLock { () -> [RecognitionSession] in
            stopped = true
            timer?.cancel()
            defer { session = nil; held = nil; pending = Data(); odd = Data(); utterance = UtteranceText() }
            return [session, held?.session].compactMap { $0 }
        }
        old.forEach { $0.cancel() }
    }

    private func open() async throws {
        let hints = lock.withLock { self.hints }
        let s = try await RecognitionSession.open(locale: locale, hints: hints) { [weak self] s, words, final in
            self?.heard(s, words, final)
        } onEnd: { [weak self] s, error in
            self?.ended(s, error)
        }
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
    private func close(_ s: RecognitionSession?) -> String? {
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

    private func give(_ s: RecognitionSession, _ data: Data) {
        s.feed(data)
        fed += data.count
        recent = (recent + data).suffix(Self.keepBytes)
    }

    /// True unless the recogniser was guessing: the middle confidence of the words is low. No confidence: trust it.
    static func sure(_ scores: [Double]) -> Bool {
        let all = scores.sorted()
        return all.isEmpty || all[all.count / 2] >= minConfidence
    }

    /// Under the lock: give the held utterance as final, unless the recogniser was guessing.
    private func release() {
        guard let h = held else { return }
        held = nil
        if Self.sure(h.scores) { post(h.text, true) }
        h.session.cancel()
    }

    private func heard(_ s: RecognitionSession, _ words: [(text: String, start: Double, end: Double, confidence: Double?)], _ final: Bool) {
        lock.withLock {
            guard !stopped else { return }
            if held?.session === s {  // the last words of an utterance that has already ended
                if final { held?.scores += words.compactMap(\.confidence); release() }
                return
            }
            guard session === s else { return }
            let before = utterance.text
            let text = words.map(\.text).joined().trimmingCharacters(in: .whitespaces)
            lastEnd = max(lastEnd, words.map(\.end).max() ?? 0)
            if final && text.isEmpty { return }
            if final { scores += words.compactMap(\.confidence) }
            utterance.hear(text, final: final, at: ProcessInfo.processInfo.systemUptime)
            guard utterance.text != before else { return }
            timer?.cancel()
            let item = DispatchWorkItem { [weak self] in self?.quietEnded() }
            timer = item
            out.asyncAfter(deadline: .now() + utterance.quiet + 0.005, execute: item)
            post(utterance.text, false)
        }
    }

    private func quietEnded() {
        let done = lock.withLock { () -> (RecognitionSession, Double)? in
            guard !stopped, let s = session, let text = utterance.endIfQuiet(at: ProcessInfo.processInfo.systemUptime) else { return nil }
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

    /// The live session failed, or ended by itself: the words of that utterance are dropped, and the ear is spent.
    private func ended(_ s: RecognitionSession, _ error: Error?) {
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
final class RecognitionSession: @unchecked Sendable {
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
        onResult: @escaping (RecognitionSession, [(text: String, start: Double, end: Double, confidence: Double?)], Bool) -> Void,
        onEnd: @escaping (RecognitionSession, Error?) -> Void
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
