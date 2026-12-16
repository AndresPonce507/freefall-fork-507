import AppKit
import Foundation
import FreefallCore

public struct SessionConfig {
    public var brainURL = URL(string: Freefall.defaultBrainURL)!
    /// Background (acting, pointer untouched) by default; Dry-run on request.
    public var mode: InputMode = .background
    public var driveConsent = false
    public var targetApp: String?
    /// `screen` (default): stream the whole display. `app`: Private mode.
    public var captureMode: CaptureMode = .defaultMode
    /// Ask before sending, deleting, paying or entering credentials. Off: never ask.
    public var confirmations = true
    /// C12: the token the brain this app started must prove it holds before anything is sent.
    /// nil: a brain he runs himself, or a remote one he chose; no proof is asked.
    public var brainToken: String?
    /// False once the engine this app started has died: its port may be another program's, so no proof is accepted.
    public var brainAlive: () -> Bool = { true }
    public var capture = CaptureOptions()
    /// Private mode with a target app: frames, element tables, AX answers and
    /// the reported frontmost app stay limited to that app.
    public var isPrivate: Bool { captureMode.guardsFrames(targetApp: targetApp) }
    public var captureEnabled = true
    /// Without an overlay (freefall-client), confirmations are answered by this policy.
    public var autoConfirm: Bool? = nil
    public var staleMs: Double = 1500
    public var flyBeforeActing = true
    /// Stop a running command when the user touches the mouse or keyboard.
    /// nil = by mode: on for drive and dry-run, off for background (the user
    /// keeps working while Freefall acts inside another app; Esc twice still
    /// stops everything).
    public var interruptOnUserInput: Bool? = nil
    /// Guide never acts, so the user's own clicks (following the pointer)
    /// never stop it.
    public var interruptsOnInput: Bool { interruptOnUserInput ?? (mode != .background && mode != .guide) }
    /// How much pointer motion counts as a takeover (Settings > Safety).
    /// Applies in Drive and Dry-run; Background keeps Standard.
    public var pointerTolerance: PointerTolerance = .standard
    public var takeoverTolerance: PointerTolerance { pointerTolerance.effective(for: mode) }
    /// Spoken `say` lines (Settings > Voice). nil = silent (freefall-client default).
    public var speech: SpeechSettings?
    public init() {}
}

/// Where Guide showed something, in global points (for logs and tests).
public struct GuideMark: Equatable, Sendable {
    public var kind: String  // point | circle | arrow | highlight | clear
    public var point: CGPoint?
    public var rect: CGRect?
    public var label: String?
    public init(kind: String, point: CGPoint? = nil, rect: CGRect? = nil, label: String? = nil) {
        self.kind = kind
        self.point = point
        self.rect = rect
        self.label = label
    }
}

/// What the UI (or freefall-client) hears about. All callbacks run on the main queue.
public struct SessionEvents {
    public var log: (String) -> Void = { _ in }
    public var connected: (SessionCreated) -> Void = { _ in }
    public var disconnected: (String) -> Void = { _ in }
    /// Esc twice or a Stop button: the app closes its mic too.
    public var halted: () -> Void = {}
    public var label: (LabelUpdated) -> Void = { _ in }
    public var task: (TaskUpdated) -> Void = { _ in }
    public var clock: (ClockReport) -> Void = { _ in }
    public var say: (String) -> Void = { _ in }
    public var error: (ErrorEvent) -> Void = { _ in }
    public var commandDone: (WireCommand, ExecOutcome) -> Void = { _, _ in }
    public var safety: (SafetyEvent, Bool) -> Void = { _, _ in }  // (event, finished)
    public var frame: (CapturedFrame) -> Void = { _ in }
    public var axQuery: (AXQuery, Int, Double) -> Void = { _, _, _ in }  // (query, elements, ms)
    /// A point or ink line was shown on the overlay.
    public var guide: (GuideMark) -> Void = { _ in }
    public init() {}
}

/// The client half of PROTOCOL.md: streams frames up, runs commands down,
/// acknowledges every line, NACKs on user input, releases held input on stop.
public final class ClientSession {
    public let config: SessionConfig
    public var events = SessionEvents()
    public let clock = SessionClock()
    public let executor: Executor
    public let connection: BrainConnection
    public let overlay: OverlayController?
    public internal(set) var sessionID: String?
    public internal(set) var busy = false {
        didSet { tap?.watchMotion(busy || !executor.held.isEmpty || yielding.on) }
    }
    public internal(set) var stopped = false
    private(set) var handshake = BrainHandshake(token: nil)
    var proofTimeout = BrainProof.timeout
    var capturer: ScreenCapturer?
    var tap: UserInputTap?
    var history: FrameHistory
    var frames = FrameMappings()
    var latest: Mapping?
    let simulation = Executor(mode: .dryRun)
    lazy var front = FrontContext(self)
    let yielding = Yielding()
    private let generationLock = NSLock()
    private var currentGeneration = UUID()
    /// Bumped by every Stop; read from `work` too, so a queued command can tell it was stopped.
    var generation: UUID {
        get { generationLock.withLock { currentGeneration } }
        set { generationLock.withLock { currentGeneration = newValue } }
    }

    func backend(for command: WireCommand) -> Executor? {
        guard !stopped else { return nil }
        if command.mode == InputMode.dryRun.rawValue { return simulation }
        guard command.mode == config.mode.rawValue,
              config.mode != .drive || config.driveConsent else { return nil }
        return executor
    }

    var queue: [WireCommand] = []
    var inFlight: WireCommand?
    let work = DispatchQueue(label: "freefall.exec")
    let axWork = DispatchQueue(label: "freefall.ax")
    var lastState: ClientState?
    var stateTimer: Timer?

    /// Speaks `say` lines; nil = silent. Replaceable (tests use a fake).
    public var speaker: SpeechEngine?
    var cues = Cues()
    let readBack = ReadBack()
    var tones: (Cues.Tone) -> Void = { $0.play() }

    public init(config: SessionConfig, overlay: OverlayController? = nil) {
        self.config = config
        self.overlay = overlay
        executor = Executor(mode: config.mode, targetApp: config.targetApp, clock: clock)
        executor.restrictClicksToTarget = config.captureMode.restrictsClicks(targetApp: config.targetApp)
        simulation.targetApp = config.targetApp  // element commands check the target even in dry-run
        connection = BrainConnection(url: config.brainURL)
        if config.brainToken != nil {
            handshake = BrainHandshake(token: config.brainToken)
            connection.requireProof()
        }
        history = FrameHistory(staleMs: config.staleMs, capacity: 512)
        if let s = config.speech { setSpeech(s) }
    }

    /// Swap the voice (Settings > Voice changed): stops the old one first.
    public func setSpeech(_ settings: SpeechSettings?) {
        speaker?.stop()
        speaker = settings.flatMap(Speech.make)
    }

    /// Silence now (talk shortcut, Esc). Queued lines are dropped too.
    public func stopSpeaking() { speaker?.stop() }

    /// His click, key or Esc counts while a step runs, while he holds the Mac, and while Claude thinks in Drive (a task is live and
    /// no question waits for his answer; Dry-run posts nothing, so nothing there is worth pausing).
    var agentBusy: Bool {
        guard config.interruptsOnInput else { return false }
        let thinking = config.mode == .drive && !yielding.live.isEmpty && overlay?.model.confirm == nil
        return busy || !executor.held.isEmpty || yielding.holds(at: clock.now()) || thinking
    }

    /// One Esc: stop talking and wipe the drawings. Esc twice still stops everything.
    func escapePressed() {
        stopSpeaking()
        overlay?.model.clearInk()
        if overlay?.model.confirm?.auto == true { overlay?.model.tapConfirm(false) }  // one Esc stops a countdown
    }

    // MARK: - Lifecycle

    public func start() {
        KeyboardLayout.shared.warmUp()
        connection.onOpen = { [weak self] in self?.opened() }
        connection.onEvent = { [weak self] in self?.handle($0) }
        connection.onClose = { [weak self] why in self?.brainClosed(why) }
        // Connect only after the takeover tap is installed in drive mode.
        let t = UserInputTap(clock: clock)
        t.tolerance = config.takeoverTolerance
        t.agentBusy = { [weak self] in self?.agentBusy ?? false }
        t.onDecision = { [weak self] d, input in
            let escape = input.kind == .keyDown && input.keyCode == Keys.escapeKeyCode
            DispatchQueue.main.async { self?.userInput(d, escape: escape, motion: input.kind == .mouseMove) }
        }
        t.onEscape = { [weak self] in
            DispatchQueue.main.async { self?.escapePressed() }
        }
        if !t.start() {
            if config.mode == .drive {
                events.disconnected("Drive requires Input Monitoring")
                return
            }
            events.log("input tap unavailable; user takeover detection is off")
        }
        tap = t
        connection.connect()
        overlay?.model.onStop = { [weak self] in self?.userStop() }
        overlay?.model.onConfirm = { [weak self] id, ok in
            self?.send(EventType.confirmReply, ConfirmReply(confirmID: id, approved: ok, reason: self?.overlay?.model.answerReason))
        }
        installCrashRelease()
    }

    public func close() {
        stopped = true
        connection.onEvent = nil
        connection.onOpen = nil
        connection.onClose = nil
        overlay?.model.dropConfirm()
        halt(nack: nil)
        front.setActive(false)
        appObservers.forEach { NSWorkspace.shared.notificationCenter.removeObserver($0) }
        appObservers.removeAll()
        capturing = true  // no more retries
        capturer?.stop()
        tap?.stop()
        stateTimer?.invalidate()
        connection.close()
    }

    func opened() {
        handshake = BrainHandshake(token: config.brainToken)  // a new nonce for every connection
        let displays = Displays.all().map(Displays.info)
        let create = SessionCreate(displays: displays, mode: config.mode, inputBackend: executor.inputBackend, targetApp: config.targetApp,
                                   capture: config.captureMode, confirmations: config.confirmations)
        var data = (try? JSONValue.from(create)) ?? [:]
        if case .object(var o) = data {
            o["drive_consent"] = .bool(config.driveConsent)
            if let nonce = handshake.nonce { o["nonce"] = .string(nonce) }
            data = .object(o)
        }
        connection.send(Envelope(type: EventType.sessionCreate, ts: clock.now(), data: data), hello: true)
        events.log("connected to brain, mode \(config.mode.rawValue)")
        if handshake.allowsTraffic { beginTraffic() } else { expectProof() }
    }

    /// Frames, state and everything else start only here: no proof needed, or it checked out.
    func beginTraffic() {
        front.trafficBegan()
        if config.captureEnabled { startCapture() }
        stateTimer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.publishState() }
    }

    func expectProof() {
        let nonce = handshake.nonce
        DispatchQueue.main.asyncAfter(deadline: .now() + proofTimeout) { [weak self] in
            guard let self, self.handshake.nonce == nonce, self.handshake.state == .waiting else { return }
            self.handshake.expire()
            self.refuseBrain(BrainProof.noAnswer)
        }
    }

    /// The first session.created must carry the right proof; a wrong or missing one ends the connection.
    func proven(_ env: Envelope) -> Bool {
        guard handshake.state == .waiting else { return handshake.allowsTraffic }
        guard case .object(let d) = env.data, config.brainAlive(), handshake.accept(BrainProof.proof(in: d)) else {
            refuseBrain(BrainProof.refusal)
            return false
        }
        connection.admit()
        beginTraffic()
        return true
    }

    /// Closed before any proof: something that is no brain answered (a file server on the port), or
    /// nothing did (the brain crashed or went away), and each gets its own true sentence.
    func brainClosed(_ why: String) {
        events.disconnected(handshake.state == .waiting ? (connection.answeredWrongly ? BrainProof.refusal : BrainProof.noAnswer) : why)
        close()
    }

    func refuseBrain(_ sentence: String) {
        events.disconnected(sentence)
        close()
        connection.refuse()
    }

    func startCapture() {
        let c = ScreenCapturer(options: configCapture(), clock: clock) { [weak self] f in
            DispatchQueue.main.async { self?.sendFrame(f) }
        }
        c.withholds = { [weak self] in self?.front.passwordAppInFront() ?? false }
        c.onLog = { [weak self] m in DispatchQueue.main.async { self?.events.log(m) } }
        c.onError = { [weak self] e in
            DispatchQueue.main.async {
                self?.events.log(e)
                if e.contains("target app exited") { self?.capturing = false }
            }
        }
        capturer = c
        c.setActive(front.active)
        capturing = true
        Task {
            do { try await c.start() } catch {
                await MainActor.run {
                    self.capturing = false
                    self.events.log("capture failed: \(error.localizedDescription)")
                }
            }
        }
        watchTargetApp()
    }

    /// False when target-app capture refused (app not on screen yet) or the
    /// bound process exited.
    var capturing = false
    var appObservers: [NSObjectProtocol] = []

    /// Private mode: when the target app launches (or relaunches) after the
    /// session started, or the user switches Space, try capture again. Each
    /// start() binds to the new process instance (pid + start time) from scratch.
    func watchTargetApp() {
        guard config.isPrivate, appObservers.isEmpty else { return }
        let ws = NSWorkspace.shared.notificationCenter
        let retry: (Notification) -> Void = { [weak self] _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                guard let self, self.connection.isOpen, !self.capturing else { return }
                self.capturer?.stop()
                self.events.log("capture: retrying target app")
                self.startCapture()
            }
        }
        appObservers = [
            ws.addObserver(forName: NSWorkspace.didLaunchApplicationNotification, object: nil, queue: .main, using: retry),
            ws.addObserver(forName: NSWorkspace.activeSpaceDidChangeNotification, object: nil, queue: .main, using: retry),
        ]
    }

    func configCapture() -> CaptureOptions {
        var o = config.capture
        if o.targetApp == nil { o.targetApp = config.targetApp }
        o.mode = config.captureMode
        // Screen mode: the display the user is working on (the pointer's).
        if o.mode == .screen, let d = Displays.containing(Displays.pointer) { o.displayID = d.id }
        return o
    }

    /// Where ink may land: the target app's windows (the process the capture
    /// is bound to), else the frame's area. Global points.
    func inkClip(_ m: Mapping?) -> [CGRect]? {
        if config.targetApp != nil {
            guard let pid = capturer?.bound?.pid else { return m.map { [Self.area($0)] } ?? [] }
            return ScreenCapturer.windowBounds(pid: pid).map { CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h) }
        }
        return m.map { [Self.area($0)] }
    }

    static func area(_ m: Mapping) -> CGRect {
        CGRect(x: m.display.x, y: m.display.y, width: m.display.widthPt, height: m.display.heightPt)
    }

    /// Point and ink lines: what they show, in global points (pure, testable).
    static func mark(for c: Command, mapping m: Mapping?, area: CGRect? = nil, at center: CGPoint? = nil) -> GuideMark? {
        func g(_ x: Int, _ y: Int) -> CGPoint? { m.map { let p = $0.toGlobal(Double(x), Double(y)); return CGPoint(x: p.x, y: p.y) } }
        switch c {
        case .pointAt(let x, let y, let label):
            guard let p = g(x, y) else { return nil }
            return GuideMark(kind: "point", point: p, rect: CGRect(origin: p, size: .zero), label: label)
        case .pointElement(_, let label):
            guard let p = center else { return nil }
            return GuideMark(kind: "point", point: p, rect: area ?? CGRect(origin: p, size: .zero), label: label)
        case .circle(let x, let y, let r):
            guard let mm = m, let p = g(x, y) else { return nil }
            let rad = Double(r) * mm.display.widthPt / Double(mm.shotW)
            return GuideMark(kind: "circle", point: p, rect: CGRect(x: p.x - rad, y: p.y - rad, width: 2 * rad, height: 2 * rad))
        case .arrow(let x1, let y1, let x2, let y2):
            guard let a = g(x1, y1), let b = g(x2, y2) else { return nil }
            return GuideMark(kind: "arrow", point: b, rect: CGRect(origin: a, size: CGSize(width: b.x - a.x, height: b.y - a.y)))
        case .highlight(let x, let y, let w, let h):
            guard let a = g(x, y), let b = g(x + w - 1, y + h - 1) else { return nil }
            return GuideMark(kind: "highlight", rect: CGRect(x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y))
        case .clearInk:
            return GuideMark(kind: "clear")
        default:
            return nil
        }
    }

    /// Draw a point or ink line. The overlay flies, the real pointer never moves.
    func show(_ c: Command, mapping: Mapping?, outcome out: ExecOutcome) {
        guard let mark = Self.mark(for: c, mapping: mapping, area: out.area, at: out.cursor) else { return }
        events.guide(mark)
        guard let o = overlay else { return }
        let until = BuddyModel.now + BuddyModel.guideInkSeconds
        let color = Theme.Palette.canopy
        let clip = inkClip(mapping)
        switch mark.kind {
        case "clear":
            o.model.clearInk()
        case "point":
            drawPoint(mark, o.model, until: until, clip: clip)
        case "arrow":
            if let r = mark.rect, let p = mark.point {
                o.model.draw(.init(shape: "arrow", rect: CGRect(origin: r.origin, size: .zero), color: color, until: until, end: p, clip: clip))
            }
        default:
            if let r = mark.rect { o.model.draw(.init(shape: mark.kind, rect: r, color: color, until: until, clip: clip)) }
        }
    }

    /// A point: the overlay flies there (the client's companion), the outline and label, or a ring where nothing flies.
    private func drawPoint(_ mark: GuideMark, _ model: BuddyModel, until: Double, clip: [CGRect]?) {
        let color = Theme.Palette.canopy
        if let p = mark.point { model.point(to: p) }
        if let label = mark.label, !label.isEmpty, let r = mark.rect {
            model.draw(.init(shape: "label", rect: r, color: color, until: until, text: label))
        }
        if let r = mark.rect, r.width > 2, r.height > 2 {  // an element: outline it too
            model.draw(.init(shape: "highlight", rect: r, color: color, until: until, clip: clip))
        } else if !model.companion, let p = mark.point {
            model.draw(.init(shape: "circle", rect: CGRect(x: p.x - 11, y: p.y - 11, width: 22, height: 22), color: color, until: until, clip: clip))
        }
    }

    // MARK: - Stop paths

    func userInput(_ d: InputArbiter.Decision, escape: Bool = false, motion: Bool = false) {
        switch d {
        case .ignore: return
        case .interrupt: if escape { halt(nack: .escape) } else { yieldToUser(motion: motion) }  // one Esc ends the task
        case .killAll:
            halt(nack: .escape)
            stopped = true
            overlay?.model.set(state: .paused, text: "Stopped")
        }
    }

    public func userStop() {
        stopped = true
        halt(nack: .escape)
    }

    /// Cancel pending work, release held input, tell the brain.
    func halt(nack scope: NackScope?) {
        if scope == nil || scope == .escape || scope == .permission {
            endYielding()
            yielding.forgetTasks()
        }
        let ids = ([inFlight] + queue.map { Optional($0) }).compactMap { $0?.cmd_id }
        queue.removeAll()
        if scope == .escape {
            overlay?.model.declineAll()  // Esc and stop answer every open question no, once
            events.halted()
            escapePressed()
        }
        inFlight = nil
        busy = false
        generation = UUID()
        // The queue may be stuck on an app that does not answer: the stop never waits for it.
        executor.stopOpen()
        FrontContext.release(on: work, { [self] in
            simulation.releaseAll()
            return executor.releaseAll()
        }, done: { [weak self] released in
            guard let self, let scope, !ids.isEmpty || scope == .escape || !released.isEmpty else { return }
            send(EventType.inputNack, InputNack(scope: scope, cmdIDs: ids, released: released))
            events.log("nack \(scope.rawValue) cmds=\(ids) released=\(released)")
        })
    }

    /// Release held keys and buttons if the process dies with them down.
    func installCrashRelease() {
        ClientSession.current = self
        atexit { ClientSession.current?.executor.releaseAll() }
        for sig in [SIGINT, SIGTERM, SIGHUP] {
            signal(sig) { s in
                ClientSession.current?.executor.releaseAll()
                signal(s, SIG_DFL)
                raise(s)
            }
        }
    }

    nonisolated(unsafe) static weak var current: ClientSession?
}
