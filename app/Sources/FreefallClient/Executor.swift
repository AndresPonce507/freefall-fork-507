import AppKit
import ApplicationServices
import Foundation
import FreefallCore

/// What happened when one command ran.
public struct ExecOutcome: Sendable {
    public var ok: Bool
    public var error: String?
    /// How it was done: "ax-press", "ax-focus", "ax-insert", "ax-value", "ax-confirm", "pid-events",
    /// "hid-events", "dry-run", "virtual", "noop".
    public var via: String
    /// Session-clock time when the OS event (or AX call) was issued.
    public var postedAt: Double?
    /// AX read-back and other facts for `computer.command.results.observed`.
    public var observed: [String: String]
    /// The OS events this command maps to (always filled, also in dry-run).
    public var planned: [OSEvent]
    /// Global point the companion should fly to, if any.
    public var cursor: CGPoint?
    /// For the user only (client log, pill), never sent to the brain: may
    /// name other apps, e.g. "Blocked by Slack".
    public var localNote: String?
    /// `point #N`: the element's frame now (global points), for the overlay.
    /// Local only, never sent.
    public var area: CGRect?

    public init(ok: Bool, error: String? = nil, via: String, postedAt: Double? = nil, observed: [String: String] = [:],
                planned: [OSEvent] = [], cursor: CGPoint? = nil)
    {
        self.ok = ok
        self.error = error
        self.via = via
        self.postedAt = postedAt
        self.observed = observed
        self.planned = planned
        self.cursor = cursor
    }

    public var observedJSON: JSONValue {
        var o: [String: JSONValue] = ["via": .string(via)]
        for (k, v) in observed { o[k] = .string(v) }
        return .object(o)
    }
}

/// Runs parsed commands in one of three modes.
///
/// * dry-run: plans OS events, posts nothing.
/// * background: AX first (press, focus, insert text, confirm), else
///   `CGEventPostToPid` to the target app; the real pointer never moves.
/// * drive: real `CGEventPost` to the HID stream (moves the pointer).
///
/// Tracks held keys and buttons and releases them on stop, NACK or crash.
/// Every posted event carries `Freefall.eventTag`.
public final class Executor {
    public var mode: InputMode
    /// App name or bundle id to aim background input at; nil = the app under the point.
    public var targetApp: String?
    public let poster: EventPoster
    public let clock: SessionClock
    public private(set) var held = HeldState()
    /// Our own pid, never targeted.
    let ownPID = ProcessInfo.processInfo.processIdentifier
    /// Where the last pid-targeted command went (held keys are released there).
    public internal(set) var lastPID: pid_t?
    /// The app `open` just brought up; keys go there until he moves to another app.
    var opened: OpenedApp?
    var lastDocument: String?  // the file an open just brought up: "show it in Finder"
    /// The app this task acts on; with no target app, keys and typing stay inside it (see `enterTask`).
    var taskApp: TaskApp?
    /// Background mode tries AX before events. Off = always CGEventPostToPid.
    public var preferAX = true
    /// OS events actually posted (not planned), for proofs and tests.
    public private(set) var postedCount = 0
    /// Element focused by the last background click, used by `type`.
    var lastFocused: AXNode?
    /// Drive mode with a target app refuses clicks that would land on another
    /// app's window. Sessions set this from the capture mode: on in Private
    /// mode, off when the whole screen is shared (the agent may act on any window).
    public var restrictClicksToTarget = true
    /// Drive mode with a target app: every on-screen window that can take the
    /// click now, front to back, marked when the target owns it; nil when the
    /// target is not running. Replaceable in tests.
    public lazy var windowStack: () -> [StackedWindow]? = { [unowned self] in
        guard let name = self.targetApp, let pid = Apps.find(name)?.processIdentifier else { return nil }
        return Self.liveStack(pid: pid)
    }

    /// The windows a HID click can land on, front to back, from
    /// CGWindowListCopyWindowInfo rows (already front to back, all layers):
    /// floating panels, banners, the Dock, menus and popovers count like any
    /// window, so another app's on top of the target blocks the point. Rows
    /// with alpha 0 are dropped. Freefall's own windows are dropped only when
    /// they ignore mouse events (`ownClickThrough`, by window number), and
    /// the parts of those that still take clicks (`ownTakingClicks`, Quartz
    /// global points) go on top as blocking.
    static func clickStack(_ info: [[String: Any]], target pid: pid_t, own: pid_t,
                           ownClickThrough: Set<Int>, ownTakingClicks: [CGRect]) -> [StackedWindow] {
        var out = ownTakingClicks.map {
            StackedWindow(x: Double($0.minX), y: Double($0.minY), w: Double($0.width), h: Double($0.height), isTarget: false, owner: "Freefall")
        }
        for w in info {
            guard let b = w[kCGWindowBounds as String] as? [String: CGFloat] else { continue }
            if let a = (w[kCGWindowAlpha as String] as? NSNumber)?.doubleValue, a <= 0 { continue }
            if Apps.isPointerLevel(w) { continue }
            let owner = (w[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value
            if owner == own, let n = (w[kCGWindowNumber as String] as? NSNumber)?.intValue, ownClickThrough.contains(n) { continue }
            out.append(StackedWindow(x: Double(b["X"] ?? 0), y: Double(b["Y"] ?? 0), w: Double(b["Width"] ?? 0), h: Double(b["Height"] ?? 0),
                                     isTarget: owner == pid && owner != own, owner: w[kCGWindowOwnerName as String] as? String))
        }
        return out
    }
    /// The `off_target_window` error line for the brain, plus a note for the
    /// user only. Another app's name never goes to the brain or a model: the
    /// error says just "blocked by another app's window", and the owner's name
    /// (kCGWindowOwnerName; "Window Server" for the menu bar) goes into the
    /// local note for the client log and the pill.
    static func offTarget(app: String, blocker: StackedWindow?) -> (error: String, localNote: String?) {
        guard let blocker else {
            return ("off_target_window: that point is not on a visible part of \(app)'s windows (a gap or the border "
                + "around them); aim inside a visible part of the app", nil)
        }
        let name = blocker.owner.flatMap { $0.isEmpty ? nil : $0 }
        return ("off_target_window: blocked by another app's window", name.map { "Blocked by \($0)" } ?? "Blocked by another window")
    }

    /// The real pointer (Quartz points), where a press without a point lands.
    public var pointerLocation: () -> (x: Double, y: Double) = {
        let p = CGEvent(source: nil)?.location ?? .zero
        return (Double(p.x), Double(p.y))
    }

    /// The frontmost app's pid: where drive-mode key events land.
    public var frontmostPID: () -> pid_t? = { Apps.frontmost?.processIdentifier }
    /// How long drive mode waits for the target to come forward after a click.
    public var frontmostWait: Double = 0.5
    /// How long `axType` polls `AXValue` after an AX write returns success, so
    /// asynchronous AX trees (Chromium/Electron `contenteditable`) settle before
    /// falling back to key events (which would otherwise insert a duplicate copy).
    public var axTypeSettleTimeout: Double = 0.2
    var axTypeSleep: (useconds_t) -> Void = { usleep($0) }
    var typing = TypingEnv()
    var reach = ReachEnv()
    var scroll = ScrollEnv()

    public init(mode: InputMode, targetApp: String? = nil, poster: EventPoster? = nil, clock: SessionClock = SessionClock()) {
        self.mode = mode
        self.targetApp = targetApp
        // Dry-run and Guide never get a poster that can reach the OS.
        self.poster = poster ?? (mode == .dryRun || mode == .guide ? RecordingPoster() : CGEventPoster())
        self.clock = clock
    }

    public var inputBackend: String {
        switch mode {
        case .dryRun, .guide: return "none"
        case .background: return "ax+pid"
        case .drive: return "cgevent"
        }
    }

    /// Guide mode's refusal, for every command that is not guide-safe.
    public static let guideRefusal = "guide_mode: Guide never acts; point, circle or say instead"

    // MARK: - Target resolution

    /// Who is really on top at a point. Replaceable in tests.
    public lazy var ownerAt: (CGPoint) -> PointOwner = { [unowned self] p in
        let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
        return info.map { Apps.ownerAt(p, in: $0, excluding: [self.ownPID]) } ?? .none
    }

    /// Why `targetPID(at:)` found no app: the off-target refusal when something covers the point, else `no_target_app`.
    func noTarget(_ point: CGPoint?, planned: [OSEvent], cursor: CGPoint?) -> ExecOutcome {
        var out = ExecOutcome(ok: false, error: "no_target_app", via: "none", planned: planned, cursor: cursor)
        if let point, case .blocked(let name) = ownerAt(point) {
            let msg = Self.offTarget(app: "", blocker: StackedWindow(x: 0, y: 0, w: 0, h: 0, isTarget: false, owner: name))
            out.error = msg.error
            out.localNote = msg.localNote
        }
        return out
    }

    /// The pid of the running app a target name stands for. Replaceable in tests.
    var runningPID: (String) -> pid_t? = { Apps.find($0)?.processIdentifier }

    public func targetPID(at point: CGPoint?) -> pid_t? {
        if let name = targetApp {
            return runningPID(name)
        }
        if let p = point {
            switch ownerAt(p) {
            case .app(let pid): return pid
            case .blocked: return nil  // a system layer or another app's window covers it: no guessing another app
            case .none: break
            }
        }
        let front = frontmostPID()
        if let o = opened, front != o.frontAtOpen, front != o.pid { opened = nil }  // he moved on
        if let o = opened { return o.pid }
        return front == ownPID ? nil : front
    }

    // MARK: - Execute

    public func execute(_ cmd: Command, mapping: Mapping?) -> ExecOutcome {
        // Guide never acts: refused before planning, so nothing is posted or held.
        if mode == .guide && !cmd.isGuideSafe {
            return ExecOutcome(ok: false, error: Self.guideRefusal, via: "none")
        }
        if cmd.element != nil {  // only executeElement acts on table ids
            return ExecOutcome(ok: false, error: "bad_command: element commands need an element table", via: "none")
        }
        if case .open(let name) = cmd { return open(name) }
        if let out = runReach(cmd) { return out }
        var planHeld = held
        let planned: [OSEvent]
        do {
            planned = try EventPlanner.plan(cmd, mapping: mapping, held: &planHeld)
        } catch {
            return ExecOutcome(ok: false, error: "no_frame_mapping", via: "none")
        }
        let cursor: CGPoint? = cmd.point.flatMap { p in
            mapping.map { m in let g = m.toGlobal(Double(p.x), Double(p.y)); return CGPoint(x: g.x, y: g.y) }
        }
        if cmd.isShow {  // points and ink: the overlay draws them, in every mode
            return ExecOutcome(ok: true, via: "overlay", postedAt: clock.now(), cursor: cursor)
        }
        switch mode {
        case .guide:
            // Only guide-safe commands get here, and they plan no input
            // (a wait plans a sleep, which the session runs off this queue).
            return ExecOutcome(ok: true, via: "noop", postedAt: clock.now(), cursor: cursor)
        case .dryRun:
            held = planHeld
            for e in planned { try? poster.post(e, to: .system) }
            return ExecOutcome(ok: true, via: cmd.isMutating || cursor != nil ? "dry-run" : "noop", postedAt: clock.now(),
                               planned: planned, cursor: cursor)
        case .drive:
            // A release without a point (`release_mouse`) always goes through.
            if targetApp != nil, restrictClicksToTarget, planned.contains(where: { $0.kind == .mouseDown || $0.kind == .scroll || ($0.kind == .mouseUp && $0.x != nil) }) {
                // HID events land on the frontmost window under the point:
                // refuse any where that is not the target app's.
                guard let stack = windowStack() else {
                    return ExecOutcome(ok: false, error: "no_target_app", via: "none", planned: planned, cursor: cursor)
                }
                if let off = CaptureSource.offTarget(planned, stack: stack, pointer: pointerLocation()) {
                    let msg = Self.offTarget(app: targetApp ?? "the target app", blocker: off.blocker)
                    var out = ExecOutcome(ok: false, error: msg.error, via: "none", planned: planned, cursor: cursor)
                    out.localNote = msg.localNote
                    return out
                }
            }
            if let c = cursor, let o = opened, planned.contains(where: { $0.kind == .mouseDown }),
               case .app(let p) = ownerAt(c), p != o.pid { opened = nil }  // a click on another app ends the opened app
            if let out = driveKeys(cmd, planned: planned, cursor: cursor) { return out }
            let t = clock.now()
            let exact: Exact?
            do {
                exact = try postTyped(cmd, planned, to: .system)
            } catch {
                return ExecOutcome(ok: false, error: "\(error)", via: "hid-events", planned: planned, cursor: cursor)
            }
            return ExecOutcome(ok: true, via: planned.isEmpty ? "noop" : "hid-events", postedAt: t, observed: Self.observed(exact), planned: planned, cursor: cursor)
        case .background:
            return background(cmd, planned: planned, planHeld: planHeld, cursor: cursor)
        }
    }

    /// Drive keys go to whatever is in front: never Freefall, never an app other than the one acted on.
    func driveKeyRefusal() -> String? {
        guard let front = frontmostPID() else { return "no_target_app: no app in front" }
        if front == ownPID { return "freefall_in_front: keys would go into Freefall's own window" }
        guard let want = targetPID(at: nil) else { return "no_target_app" }
        return front == want ? nil : "off_target_app: keys would reach another app"
    }

    func postAll(_ evs: [OSEvent], to target: PostTarget) throws {
        do {
            for e in evs {
                let to = OwnShortcut.route(e, target, front: frontmostPID)
                if to == .system { OwnShortcut.noted(e) }
                try poster.post(e, to: to)
                if e.kind != .sleep { postedCount += 1 }
                // Track only events actually posted, including partial chords and drags.
                switch e.kind {
                case .keyDown:
                    if let key = e.key, !held.keys.contains(key) { held.keys.append(key) }
                case .keyUp: held.keys.removeAll { $0 == e.key }
                case .mouseDown: held.button = e.button
                case .mouseUp: held.button = nil
                default: break
                }
            }
        } catch {
            releaseAll()
            throw error
        }
    }

    /// A point on another app than the one `open` brought up ends that app's turn: he acts on another app now.
    func endOpened(unlessOn pid: pid_t, cursor: CGPoint?) {
        if cursor != nil, let o = opened, o.pid != pid { opened = nil }
    }

    /// Keys or a button held on another app are let go; true when that happened.
    func releasedHeld(awayFrom pid: pid_t) -> Bool {
        guard !held.isEmpty, lastPID != pid else { return false }
        releaseAll()
        return true
    }

    func background(_ cmd: Command, planned: [OSEvent], planHeld: HeldState, cursor: CGPoint?) -> ExecOutcome {
        func fail(_ why: String) -> ExecOutcome { ExecOutcome(ok: false, error: why, via: "none", planned: planned, cursor: cursor) }

        if let out = withoutInput(cmd, planned: planned, cursor: cursor) { return out }
        guard let pid = pidFor(cmd, at: cursor) else { return noTarget(cursor, planned: planned, cursor: cursor) }
        if let why = enterTask(cmd, pid: pid, cursor: cursor) { return fail(why) }
        if releasedHeld(awayFrom: pid) { return fail("target_changed") }
        lastPID = pid
        endOpened(unlessOn: pid, cursor: cursor)
        let app = AXNode.application(pid: pid)
        if case .scroll = cmd { return scrolled(planned: planned, pid: pid, cursor: cursor) }

        if preferAX, let out = axFirst(cmd, app: app, planned: planned, cursor: cursor) { return out }

        // Fallback: events to the process; the real pointer stays put.
        let t = clock.now()
        let exact: Exact?
        do {
            exact = try postTyped(cmd, planned, to: .process(pid))
        } catch {
            return fail("\(error)")
        }
        var observed: [String: String] = ["pid": String(pid)]
        if let f = app.focused { observed.merge(f.summary.mapValues { $0 }, uniquingKeysWith: { a, _ in a }) }
        observed.merge(Self.observed(exact)) { _, new in new }
        return ExecOutcome(ok: true, via: planned.isEmpty ? "noop" : "pid-events", postedAt: t, observed: observed, planned: planned, cursor: cursor)
    }

    // MARK: - open "name"

    /// Name -> app or folder on this Mac (OpenTarget), else a running app by
    /// name or bundle id. Replaceable in tests.
    public var resolveOpen: (String) -> OpenTarget? = { name in
        let fm = FileManager.default
        let isFolder: (String) -> Bool = { p in
            var dir: ObjCBool = false
            return fm.fileExists(atPath: p, isDirectory: &dir) && dir.boolValue && !NSWorkspace.shared.isFilePackage(atPath: p)
        }
        let isFile = Executor.isPlainFile
        if let t = OpenTarget.resolve(name, home: fm.homeDirectoryForCurrentUser.path, isFolder: isFolder,
                                      list: { (try? fm.contentsOfDirectory(atPath: $0)) ?? [] }, isFile: isFile,
                                      newest: { FileFind.find("newest " + $0).first }) {
            return t
        }
        if !name.hasPrefix("/"), !name.hasPrefix("~"), let url = Apps.find(name)?.bundleURL { return .app(path: url.path) }
        return nil
    }

    /// Opens the app (NSWorkspace) or the folder (in Finder). `activate`:
    /// bring it forward (drive); background opens without taking focus.
    /// Returns an error string or nil. Replaceable in tests.
    public lazy var performOpen: (OpenTarget, Bool) -> String? = { [unowned self] target, activate in
        let ws = NSWorkspace.shared
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.activates = activate
        let done = DispatchSemaphore(value: 0)
        var failed = false
        switch target {
        case .app(let path):
            ws.openApplication(at: URL(fileURLWithPath: path), configuration: cfg) { _, e in
                failed = e != nil
                done.signal()
            }
        case .folder(let path):
            // Finder, never the folder's default handler: a folder only ever shows in Finder.
            guard let finder = ws.urlForApplication(withBundleIdentifier: "com.apple.finder") else { return "open_failed" }
            ws.open([URL(fileURLWithPath: path, isDirectory: true)], withApplicationAt: finder, configuration: cfg) { _, e in
                failed = e != nil
                done.signal()
            }
        case .document, .reveal: return self.openFile(target, cfg)
        case .web(let url):
            guard let u = URL(string: url) else { return "open_failed" }
            let finished: (NSRunningApplication?, Error?) -> Void = { _, e in
                failed = e != nil
                done.signal()
            }
            if let app = webApp(for: u) { ws.open([u], withApplicationAt: app, configuration: cfg, completionHandler: finished) }
            else { ws.open(u, configuration: cfg, completionHandler: finished) }
        }
        if let err = self.awaitLaunch(done) { return err }
        return failed ? "open_failed" : nil
    }

    /// The app that can open this web address and is in front now, else nil: the address then goes to his default browser.
    /// `frontApp` and `webHandlers` are replaced in tests, so nothing really opens.
    public var frontApp: () -> URL? = { Apps.frontmost?.bundleURL }
    public var webHandlers: (URL) -> [URL] = { NSWorkspace.shared.urlsForApplications(toOpen: $0) }
    func webApp(for url: URL) -> URL? {
        frontApp().flatMap { front in webHandlers(url).contains { $0.path == front.path } ? front : nil }
    }

    /// The pid of the app (Finder for a folder, the browser for a web page) an open brought up, once it runs.
    lazy var openedPID: (OpenTarget) -> pid_t? = { [unowned self] target in
        switch target {
        case .app(let path): return Bundle(path: path)?.bundleIdentifier.flatMap { Apps.find($0)?.processIdentifier }
        case .folder, .reveal: return Apps.find("com.apple.finder")?.processIdentifier
        case .document(let path): return documentOpenerPID(path)
        case .web(let url):
            return URL(string: url).flatMap { webApp(for: $0) ?? NSWorkspace.shared.urlForApplication(toOpen: $0) }
                .flatMap { Bundle(url: $0)?.bundleIdentifier }.flatMap { Apps.find($0)?.processIdentifier }
        }
    }
    var hasWindow: (pid_t) -> Bool = { !AXNode.application(pid: $0).windows.isEmpty }
    var openSleep: (Double) -> Void = { usleep(UInt32($0 * 1_000_000)) }
    let openStop = OpenStop()

    /// With a target app, `open` may only bring that app forward.
    func isTargetApp(_ path: String) -> Bool {
        guard let t = targetApp?.lowercased() else { return true }
        let url = URL(fileURLWithPath: path).standardizedFileURL
        if let running = Apps.find(t)?.bundleURL?.standardizedFileURL, running == url { return true }
        if url.deletingPathExtension().lastPathComponent.lowercased() == t { return true }
        return Bundle(url: url)?.bundleIdentifier?.lowercased() == t
    }

    /// `open "name"`: no input events. Dry-run resolves and reports only.
    /// Every open comes forward, in every acting mode: he asked to see it.
    /// A session with a target app opens only that app. What the
    /// brain gets back is the kind (app or folder), never another app's name.
    func open(_ name: String) -> ExecOutcome {
        func fail(_ why: String) -> ExecOutcome { ExecOutcome(ok: false, error: why, via: "none") }
        let armed = openStop.epoch
        func stopped() -> Bool { openStop.isStopped || openStop.epoch != armed }
        // execute() refuses this first in Guide; kept here too so no path opens an app.
        if mode == .guide { return fail(Self.guideRefusal) }
        guard let target = resolveOpen(name == "reveal it" ? lastDocument.map { "reveal " + $0 } ?? name : name) else { return fail("open_not_found") }
        let kind = target.kind
        if case .app(let path) = target { if !isTargetApp(path) { return fail("off_target_app") } } else if targetApp != nil { return fail("off_target_app") }
        if mode == .dryRun {
            return ExecOutcome(ok: true, via: "dry-run", postedAt: clock.now(), observed: ["open": kind])
        }
        let t = clock.now()
        let front = frontmostPID()
        if stopped() { return fail("stopped") }
        if let err = performOpen(target, true) { return fail(err) }
        // Answer once the app runs with a window, or after 3 s, so the next line does not race its launch.
        guard awaitWindow(target), !stopped() else { return fail("stopped") }
        if let pid = openedPID(target) {
            opened = OpenedApp(pid: pid, frontAtOpen: front)
            taskApp = TaskApp(pid: pid, at: clock.now())
        }
        lastDocument = target.file ?? lastDocument
        return ExecOutcome(ok: true, via: "workspace", postedAt: t, observed: ["open": kind])
    }

    // MARK: - Stop

    /// Release every held key and button. Returns the names released
    /// (for `computer.input.nack.released`).
    @discardableResult
    public func releaseAll() -> [String] {
        taskApp = nil  // a stop ends the task
        let names = held.names
        guard !names.isEmpty else { return [] }
        let evs = EventPlanner.releaseAll(&held)
        switch mode {
        case .dryRun, .guide: break
        case .drive: for e in evs { try? poster.post(e, to: .system) }
        case .background:
            if let pid = lastPID { for e in evs { try? poster.post(e, to: .process(pid)) } }
        }
        return names
    }
}
