import AVFoundation
import CoreAudio
import FreefallClient
import FreefallCore
import Foundation

/// What the microphone gives Talk. `MicStreamer` is the real one.
protocol Microphone: AnyObject {
    var onChunk: ((Data) -> Void)? { get set }
    var onLevel: ((Double) -> Void)? { get set }
    var onFailure: ((Error) -> Void)? { get set }
    var permission: AVAuthorizationStatus { get }
    func prepare()
    func start() throws
    func stop()
}

/// What Talk needs from the Mac's session. `ClientSession` is the real one.
protocol TalkSession: AnyObject {
    var speaking: Bool { get }
    var spokenLine: String { get }
    var namesOnScreen: [String] { get }
    func setActive(_ on: Bool)
    func resumeInput()
    func stopSpeaking()
    func hear(utterance: String, text: String, final: Bool)
}

extension MicStreamer: Microphone {}
extension ClientSession: TalkSession {
    var speaking: Bool { speaker?.speaking ?? false }
    var spokenLine: String { speaker?.spokenLine ?? "" }
}

/// A ready ear (made and started), or nil: this Mac has none (Dictation is off, not allowed or not installed).
/// The two handlers are set on the ear before it starts.
typealias EarMaker = (
    _ hints: [String], _ onText: @escaping (String, Bool) -> Void, _ onError: @escaping (Error) -> Void,
    _ done: @escaping (Ear?) -> Void
) -> Void
/// Runs `work` after `seconds` on the main thread; the result cancels it.
typealias Later = (_ seconds: TimeInterval, _ work: @escaping () -> Void) -> () -> Void

/// One press of ⌘R to the next: the microphone, the ear and the session. Main thread only.
///
/// While on, the microphone feeds the ear and every text it gives goes to the session as it comes
/// (while Freefall speaks, only his stop word: see TalkEcho).
/// Sound that comes before the ear is ready is kept and fed first. An ear that fails is replaced at once
/// with the microphone still open; a second failure with no word between, or no ear in `earSeconds`,
/// closes it and says so. His sound never leaves the Mac. What he says while there is no session waits
/// 10 seconds for one. Finishing ends the words not settled yet and closes; dropping (Esc twice, a lost
/// connection) closes and sends nothing more.
final class Talk {
    enum Phase: Equatable { case listening, thinking, idle }
    private struct Said { var utterance: String, text: String, final: Bool }

    /// Five minutes without a word closes it. Quiet does not count while a task runs.
    static let silenceSeconds: TimeInterval = 300
    /// A task that seems to run holds it open no longer than this without a word (a record stuck on "active" must not).
    static let taskHoldSeconds: TimeInterval = 900
    /// After an ear fails mid-sentence, the rest of that sentence may still come for this long.
    static let tailSeconds: TimeInterval = 3
    /// The session stays "on" this long after the second press, for the words just sent to run.
    static let lingerSeconds: TimeInterval = 15
    /// With no working ear for this long, in all, he is told and the microphone closes (so at most this much sound is kept).
    static let earSeconds: TimeInterval = 8
    /// The ear gets this long to hand over his last words when he presses again.
    static let finishSeconds: TimeInterval = 1
    static let noPermission = "Microphone is off for Freefall. Turn it on in System Settings > Privacy & Security."
    static let cantHear = "Freefall can't hear you right now. Press \(Freefall.talkShortcut) to try again."
    static let noDictation = "Freefall can't hear you. Turn on Dictation and allow Speech Recognition for Freefall in System Settings."
    static let micFailed = "The microphone stopped. Press the shortcut to try again."
    static let quietClosed = "The microphone closed after five quiet minutes. Press \(Freefall.talkShortcut) to talk again."
    static let missed = "Freefall missed that. Say it again."
    static let engineLost = "Freefall lost its engine. Press \(Freefall.talkShortcut) and say it again."

    var session: () -> TalkSession? = { nil }
    /// A task is running, so the session stays on.
    var keepActive: () -> Bool = { false }
    var onPhase: (Phase) -> Void = { _ in }
    var onLevel: (Double) -> Void = { _ in }
    var onError: (String) -> Void = { _ in }
    /// His words as the ear gives them (partial or final), for the capsule.
    var onWords: (String, Bool) -> Void = { _, _ in }
    /// Names of apps for the ear to hear right, running ones first.
    var appNames: () -> [String] = { [] }
    var onNotice: (String) -> Void = { _ in }

    private(set) var open = false
    var partial = false
    var partialText = ""  // the unfinished utterance last sent
    var wasSpeaking = false
    private let waiting = Outbox<Said>()
    private let mic: Microphone
    private let makeEar: EarMaker
    private let later: Later
    /// The ear in use; nil while the first or a replacement is on its way.
    var ear: Ear?
    /// Which ear is wanted now; an older one's readiness and errors are ignored.
    private(set) var attempt = 0
    var retired = 0  // ears up to this one were thrown away on purpose: a text they still held is ignored
    /// Ears lost in a row with no word between.
    private var failures = 0
    private var kept: [Data] = []
    var finishAsked = false
    /// He pressed again while the last words were finishing: the microphone opens when they have closed.
    private var again = false
    var generation = 0
    var utterance = 1
    private var sentWords = false
    private var cancelSilence: (() -> Void)?
    private var cancelDeaf: (() -> Void)?
    private var closing: Task<Void, Never>?
    private var lostTold = false
    /// Quiet time counted while a task held it open.
    private var quiet: TimeInterval = 0
    /// The rest of a sentence a failed ear began: ignored up to its first finished utterance, never run alone.
    private var tail = false
    private var tailHeard = false

    init(mic: Microphone, makeEar: @escaping EarMaker, later: @escaping Later) {
        self.mic = mic
        self.makeEar = makeEar
        self.later = later
    }

    func start() {
        session()?.stopSpeaking()
        guard !open || !finishAsked else {
            again = true
            return onPhase(.listening)  // on again, so letting go now is a stop
        }
        guard !open else { return }
        lostTold = false
        guard mic.permission != .denied, mic.permission != .restricted else { return onError(Self.noPermission) }
        generation += 1
        let g = generation
        mic.onChunk = { [weak self] c in DispatchQueue.main.async { self?.chunk(c, g) } }
        mic.onLevel = { [weak self] l in DispatchQueue.main.async { self?.level(l, g) } }
        mic.onFailure = { [weak self] _ in DispatchQueue.main.async { self?.failed(g) } }
        do { try mic.start() } catch { return onError("The microphone would not start.") }
        open = true
        ear = nil
        failures = 0
        sentWords = false
        quiet = 0
        tail = false
        wasSpeaking = false
        attach()
        armSilence()
        onPhase(.listening)
        armDeaf(g)
        wantEar(g)
    }

    /// The second press: end the words not settled yet, let them run, then close.
    func finish() {
        guard open else { return }
        guard !finishAsked else {  // a stop before the reopen cancels the reopen
            if again { again = false; onPhase(.thinking) }
            return
        }
        finishAsked = true
        mic.stop()  // its last piece of sound comes out first
        onPhase(.thinking)
        if ear == nil { return }  // the ear is not ready: earReady carries on
        runFinish()
    }

    /// Esc twice or a lost connection: close and send nothing more.
    func drop() {
        waiting.discard()
        again = false
        guard open else { return }
        sentWords = false
        shutDown(.idle)
    }

    /// The engine went away while the microphone was open or a task or question was up: close it and say so once.
    func engineLost(taskUp: Bool = false) {
        guard open || taskUp, !lostTold else { return }
        lostTold = true
        drop()
        onError(Self.engineLost)
    }

    /// A new session is up (or the first one): tell it, and give it what waited for it.
    func sessionReady() {
        lostTold = false
        attach()
    }

    /// Get the audio engine ready so the first word is not cut. Not with Bluetooth headphones: a ready
    /// microphone switches them to call quality until it is closed.
    func prepareMic() { if !Self.defaultInputIsBluetooth() { mic.prepare() } }

    /// A task ended: with the microphone closed there is nothing to keep on for.
    func taskEnded() {
        if open { armSilence() } else { settle() }  // open: the five quiet minutes start from here
    }

    /// Resolves when the finishing started by `finish()` is done.
    func closed() async { await closing?.value }

    /// Returns once everything the microphone and the ear queued for the main thread has run.
    static func mainTurn() async {
        await withCheckedContinuation { c in DispatchQueue.main.async { c.resume() } }
    }

    static let mainLater: Later = { seconds, work in
        let item = DispatchWorkItem(block: work)
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: item)
        return { item.cancel() }
    }

    // MARK: - Sound and words

    private func chunk(_ data: Data, _ g: Int) {
        guard g == generation, open else { return }
        syncVoice()
        if let ear { ear.feed(data) } else if session()?.speaking != true { kept.append(data) }  // never kept: it would come back as his words
    }

    private func level(_ l: Double, _ g: Int) {
        guard g == generation, open else { return }
        onLevel(l)
    }

    func wantEar(_ g: Int) {
        attempt += 1
        let a = attempt
        makeEar(
            Self.hints(screen: session()?.namesOnScreen ?? [], apps: appNames()),
            { [weak self] text, final in DispatchQueue.main.async { if let self, a > self.retired { self.heard(text, final, g) } } },
            { [weak self] _ in DispatchQueue.main.async { self?.earFailed(g, a) } }
        ) { [weak self] ear in self?.earReady(ear, g, a) }
    }

    /// No ear by the limit: he is told and it closes. Started once, when the first ear is wanted or one is lost.
    func armDeaf(_ g: Int) {
        guard cancelDeaf == nil else { return }
        cancelDeaf = later(Self.earSeconds) { [weak self] in
            guard let self, g == self.generation, self.ear == nil else { return }
            self.closeDeaf(Self.cantHear)
        }
    }

    private func earReady(_ made: Ear?, _ g: Int, _ a: Int) {
        guard g == generation, open, a == attempt, ear == nil else { made?.stop(); return }  // too late: it failed or timed out
        guard let made else { return closeDeaf(Self.noDictation) }
        cancelDeaf?()
        cancelDeaf = nil
        ear = made
        kept.forEach(made.feed)
        kept = []
        if finishAsked { runFinish() }
    }

    private func heard(_ text: String, _ final: Bool, _ g: Int) {
        var words = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard g == generation, open, !words.isEmpty else { return }
        syncVoice()
        var final = final
        if session()?.speaking == true {
            guard let passed = overVoice(words) else { return }
            words = passed
            final = true
        }
        deliver(words, final)
    }

    /// His words go to the session (or wait for it).
    func deliver(_ words: String, _ final: Bool) {
        armSilence()
        quiet = 0
        let stops = UtteranceText.isStop(words)  // the engine's stop words (`UtteranceText.stops`): said alone, they always get through
        if tail, !stops {  // the rest of a broken sentence: none of it runs
            tailHeard = true
            tail = !final
            return
        }
        failures = 0
        onWords(words, final)
        partial = !final
        partialText = final ? "" : words
        let said = Said(utterance: "u_\(utterance)", text: words, final: final)
        if final { utterance += 1 }
        guard let s = session() else { return waiting.hold(said) }
        s.hear(utterance: said.utterance, text: said.text, final: said.final)
        sentWords = true
    }

    /// The ear died: replace it at once; the second one in a row, or any after the second press, closes.
    private func earFailed(_ g: Int, _ a: Int) {
        guard g == generation, open, a == attempt else { return }
        ear?.stop()
        ear = nil
        failures += 1
        if finishAsked || failures >= 2 { return closeDeaf(Self.cantHear) }
        if partial {  // the half-said one is dropped: never reuse its number, tell him, and let its rest go too
            utterance += 1
            onError(Self.missed)
            dropTail(g)
        }
        partial = false
        armDeaf(g)
        wantEar(g)
    }

    private func dropTail(_ g: Int) {
        tail = true
        tailHeard = false
        _ = later(Self.tailSeconds) { [weak self] in  // no rest came: what he says next is new
            guard let self, g == self.generation, !self.tailHeard else { return }
            self.tail = false
        }
    }

    /// Nothing can hear him: close and say why. After the second press only lost words are told.
    private func closeDeaf(_ why: String) {
        let running = finishAsked && sentWords, lost = partial
        shutDown(running ? .thinking : .idle)
        if !running || lost { onError(why) }
    }

    private func failed(_ g: Int) {
        guard g == generation, open else { return }
        sentWords = false
        shutDown(.idle)
        onError(Self.micFailed)
    }

    // MARK: - Closing

    private func runFinish() {
        let g = generation
        closing = Task { @MainActor [self] in
            guard g == generation else { return }
            if let ear {
                await Self.upTo(Self.finishSeconds) { await ear.finish() }
                await Self.mainTurn()  // its final text is on its way to the main thread
            }
            guard g == generation else { return }
            shutDown(.thinking)
        }
    }

    private func armSilence() {
        cancelSilence?()
        let g = generation
        cancelSilence = later(Self.silenceSeconds) { [weak self] in
            guard let self, g == self.generation else { return }
            self.quiet += Self.silenceSeconds
            if self.keepActive(), self.quiet < Self.taskHoldSeconds { return self.armSilence() }  // a task runs: stay on, count again later
            self.sentWords = false
            self.shutDown(.idle)
            self.onNotice(Self.quietClosed)
        }
    }

    private func shutDown(_ phase: Phase) {
        generation += 1
        cancelSilence?()
        cancelSilence = nil
        mic.stop()
        prepareMic()  // ready for the next press
        cancelDeaf?()
        cancelDeaf = nil
        ear?.stop()
        ear = nil
        kept = []
        open = false
        tail = false
        if partial { utterance += 1 }  // the engine closed the half-said one; never reuse its number
        partial = false
        if phase != .thinking { waiting.discard() }
        finishAsked = false
        onLevel(0)
        if phase != .thinking { onPhase(phase) }
        if sentWords { linger() } else { settle() }
        if again {
            again = false
            start()
            if !open { onPhase(.idle) }  // it would not open: no longer "on"
        }
    }

    private func linger() { _ = later(Self.lingerSeconds) { [weak self] in self?.settle() } }

    /// The session goes back to normal when nothing needs it: closed and no task running.
    private func settle() {
        guard !open, !keepActive() else { return }
        session()?.setActive(false)
    }

    private func attach() {
        guard let s = session() else { return }
        var items: [Said] = []
        waiting.release { items.append($0) }
        guard open || !items.isEmpty else { return }
        s.resumeInput()
        s.setActive(true)
        for (i, w) in items.enumerated() {
            if i + 1 < items.count, items[i + 1].utterance == w.utterance { continue }
            s.hear(utterance: w.utterance, text: w.text, final: w.final)
            sentWords = true
        }
        if !open { linger() }
    }

    /// Waits for `work`, but no longer than `seconds`; slower work goes on by itself.
    static func upTo(_ seconds: TimeInterval, _ work: @escaping () async -> Void) async {
        let (done, signal) = AsyncStream.makeStream(of: Void.self)
        Task {
            await work()
            signal.yield()
        }
        let timer = Task {
            try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
            signal.yield()
        }
        for await _ in done { break }
        timer.cancel()
    }
}

extension AppState {
    /// The one Talk of the app, wired to the microphone, the current session and the popover.
    func makeTalk() -> Talk {
        let t = Talk(mic: mic, makeEar: makeEar, later: Talk.mainLater)
        t.session = { [weak self] in self?.session }
        t.keepActive = { [weak self] in
            guard let self else { return false }
            return TalkKey.working(tasks: tasks, session: brainSession, connected: status == .connected)
        }
        t.onLevel = { [weak self] in self?.overlay.model.setMicLevel($0) }
        t.appNames = { Self.appNames() }
        t.onWords = { [weak self] words, _ in
            guard let self, let shown = Talk.shown(words, passwordApp: session?.passwordAppInFront ?? false, capturable: overlay.visibleToCapture) else { return }
            overlay.model.transcript(shown)
        }
        mic.onIdleChange = { [weak t] in t?.prepareMic() }
        t.onError = { [weak self] why in
            self?.talkError = why
            self?.overlay.model.showError(why)
        }
        t.onNotice = { [weak self] in self?.overlay.model.say($0) }
        t.onPhase = { [weak self] phase in
            guard let self else { return }
            listening = phase == .listening
            if phase == .listening { talkError = nil; noteLanguages() }
            overlay.model.set(state: phase == .listening ? .listening : phase == .thinking ? .thinking : .idle)
        }
        return t
    }

    private static var languagesNoted = false
    /// Once per launch: a language of his that dictation could hear, but is not installed there.
    func noteLanguages() {
        guard !Self.languagesNoted else { return }
        Self.languagesNoted = true
        Task { @MainActor in if let note = await Ears.notice(Locale.preferredLanguages) { talkError = note } }
    }

    /// A sentence the ear was only guessing at is not run; he is told, not left in silence.
    func earDropped() {
        talkError = Ears.otherLanguage + ". Choose your language in Settings > Voice."
        overlay.model.showError(Ears.otherLanguage)
    }

    /// The Mac's own recogniser, started with the names on screen; nil when this Mac has none.
    func makeEar(_ hints: [String], _ onText: @escaping (String, Bool) -> Void, _ onError: @escaping (Error) -> Void,
                 _ done: @escaping (Ear?) -> Void) {
        let locale = Ears.locale(defaults.string(forKey: Ears.languageKey))
        Task { @MainActor in
            let dropped = { DispatchQueue.main.async { [weak self] in self?.earDropped() } }
            guard let ear = await Ears.make(locale: locale, onDropped: dropped) else { return done(nil) }
            ear.onText = onText
            ear.onError = onError
            do {
                try await ear.start(hints: hints)
                done(ear)
            } catch {
                ear.stop()
                done(nil)
            }
        }
    }
}
