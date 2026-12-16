import AppKit
import FreefallCore

/// The mapping of each frame sent, kept for 10 s so a command written against a frame
/// from a burst ago still lands where its author saw it.
struct FrameMappings {
    static let keep = 10.0
    private var entries: [(seq: UInt32, ts: Double, mapping: Mapping)] = []

    mutating func record(seq: UInt32, ts: Double, mapping: Mapping) {
        entries.append((seq, ts, mapping))
        entries.removeFirst(entries.prefix { ts - $0.ts > Self.keep }.count)
    }

    subscript(seq: UInt32) -> Mapping? { entries.last { $0.seq == seq }?.mapping }
}

/// What the brain is told about the app in front, and when it is read: the list of its elements
/// after a frame that changed, its menu once per app change, nothing at all while Freefall is off.
/// Reads run one at a time off the main thread, the newest frame first; their results come back
/// to the main thread, where they are dropped if Freefall was turned off or the app left meanwhile.
final class FrontContext {
    /// The engine's list of password apps (`session.created`); nil from an older engine, and then nothing is read.
    /// The capture queue reads it too, so it sits behind a lock.
    var passwordApps: [String]? {
        get { lock.withLock { listed } }
        set { lock.withLock { listed = newValue } }
    }
    private let lock = NSLock()
    private var listed: [String]?
    /// The system's own apps are on the engine's list because they may show a password; Claude still sees and uses them.
    private static let system: Set<String> = ["uninstall", "installer", "systemsettings", "systempreferences", "settings", "ajustesdelsistema", "preferenciasdelsistema"]
    struct App: Equatable {
        var pid: pid_t
        var name: String
        var bundle: String?
        var running: NSRunningApplication?

        init(pid: pid_t, name: String, bundle: String? = nil, running: NSRunningApplication? = nil) {
            self.pid = pid
            self.name = name
            self.bundle = bundle
            self.running = running
        }

        init?(_ r: NSRunningApplication?) {
            guard let r else { return nil }
            self.init(pid: r.processIdentifier, name: r.localizedName ?? r.bundleIdentifier ?? "app", bundle: r.bundleIdentifier, running: r)
        }

        static func == (a: App, b: App) -> Bool { a.pid == b.pid && a.bundle == b.bundle }
    }

    /// Where work runs; tests run it all inline.
    struct Hop {
        var off: (@escaping () -> Void) -> Void
        var back: (@escaping () -> Void) -> Void
        var after: (TimeInterval, @escaping () -> Void) -> Void

        static let inline = Hop(off: { $0() }, back: { $0() }, after: { $1() })
        static func live(_ queue: DispatchQueue) -> Hop {
            Hop(off: { queue.async(execute: $0) }, back: { DispatchQueue.main.async(execute: $0) },
                after: { DispatchQueue.main.asyncAfter(deadline: .now() + $0, execute: $1) })
        }
    }

    private struct Pending {
        var seq: UInt32
        var mapping: Mapping
        var changed: Bool
    }

    /// A burst of app switches is read once, after it settles.
    static let settle = 0.12
    static let ownPID = ProcessInfo.processInfo.processIdentifier

    weak var session: ClientSession?
    var hop: Hop
    /// Least time between two reads.
    var gap = 0.15
    /// The pause before each read after one that found nothing, growing with the empty reads in a row; the last holds on.
    static let emptyPauses = [0.2, 0.4, 0.8, 1.0]
    /// How many times in a row an empty read is read again by itself; a changing screen still reads, one pause apart.
    static let retryLimit = 10
    var watchesWorkspace = true
    var systemFront: () -> App? = { App(Apps.frontmost) }
    var readMenu: (App) -> [MenuCommand] = { MenuCommands.read(of: $0.running) }
    var readTable: (App, Mapping) -> (entries: [ElementEntry<AXNode>], truncated: Bool, nothing: NothingListed?) = { ElementReader.read(of: $0.running, mapping: $1) }
    var readTitle: (App) -> String? = { ElementReader.windowTitle(of: $0.running) }
    lazy var emit: (String, any Encodable) -> Void = { [weak self] type, payload in
        guard let s = self?.session else { return }
        guard s.connection.isOpen else {
            if let menu = payload as? AXMenu { self?.dueMenu = menu }
            return
        }
        s.send(type, payload)
    }

    /// Takes one picture of the display at its full size, for reading words; nil when there is none to take.
    lazy var takePicture: (@escaping (ScreenWordsReader.Picture?) -> Void) -> Void = { [weak self] done in
        guard let capturer = self?.session?.capturer else { return done(nil) }
        Task { done(await capturer.fullSizePicture()) }
    }
    var readWords: (ScreenWordsReader.Picture, [AXElementInfo]) -> [AXElementInfo] = { ScreenWords.read($0.image, mapping: $0.mapping, listed: $1) }
    lazy var words = ScreenWordsReader(read: { [weak self] in self?.readWords($0, $1) ?? [] }) { [weak self] picture, found in
        self?.hop.back { self?.wordsRead(picture, found) }
    }
    /// The words of each table that has some, to click by `press #n`.
    private(set) var wordTables: [String: WordTable] = [:]
    private var wordsToken = 0
    private var wordsFor: WordsAsk?
    private var wordsOn: (id: String, found: [AXElementInfo])?
    /// Where the words of the screen stand: `due` since it last moved (or never read), `waiting` for it to be quiet, `done` once read.
    private enum WordsState { case due, waiting, done }
    private var wordsState = WordsState.due
    private var moving = MovingAreas()
    /// Longer than one frame gap at 4 fps, so a screen that changes every frame is never read.
    static let wordsQuiet = 0.4
    /// The biggest change, in frame pixels on a side, that is still only a caret blinking.
    static let blink = 24
    /// Who is on top at a point, from one look at the windows; replaceable in tests.
    var windowOwners: () -> (CGPoint) -> PointOwner = {
        let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
        return { p in info.map { Apps.ownerAt(p, in: $0, excluding: [FrontContext.ownPID]) } ?? .none }
    }

    private(set) var active = false
    var tables = ElementTableStore<AXNode>(capacity: 32)
    private(set) var lastTable: (id: String, pid: pid_t?, entries: [ElementEntry<AXNode>], size: [Int])?
    private var app: App?
    private var latest: (seq: UInt32, mapping: Mapping)?
    private var pending: Pending?
    private var reading = false, waiting = false, emptyReads = 0
    private var lastEnd = -Double.infinity, lastTook = 0.0
    /// The menu read before the engine was there; it goes out once traffic begins.
    private var dueMenu: AXMenu?
    var uptime: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
    private var generation = 0
    private var shownDisplay: UInt32?, displaysDue = false
    private var observer: NSObjectProtocol?

    init(_ session: ClientSession) {
        self.session = session
        hop = .live(session.axWork)
    }

    private var wholeScreen: Bool { session?.config.targetApp == nil }

    /// A session with a target app reads that app always; a whole-screen one reads the front app while Freefall is on.
    private var shouldRead: Bool {
        guard let s = session, !s.stopped else { return false }
        return s.config.targetApp != nil || active
    }

    // MARK: on and off

    func setActive(_ on: Bool) {
        guard on != active else { return }
        active = on
        generation += 1
        pending = nil
        wordsToken += 1
        wordsState = .due
        session?.capturer?.setActive(on)
        if on {
            session?.resumeInput()
            if readsWords { words.warmUp() }
            guard wholeScreen else { return }
            watch()
            activated(systemFront())
        } else {
            unwatch()
            hop.off { WebAXSwitch.shared.restore() }
            app = nil
            dueMenu = nil
            lastTable = nil
            tables.removeAll()
            wordTables = [:]
            wordsOn = nil
            wordsFor = nil
            emptyReads = 0
        }
    }

    private func watch() {
        guard watchesWorkspace, observer == nil else { return }
        observer = NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil,
                                                                     queue: .main) { [weak self] n in
            self?.activated(App(n.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication))
        }
    }

    private func unwatch() {
        observer.map(NSWorkspace.shared.notificationCenter.removeObserver)
        observer = nil
    }

    // MARK: reading

    /// A frame went to the brain. Its table is read only when the frame changed; else the old table is said to still hold.
    func sent(_ f: CapturedFrame) {
        latest = (f.seq, f.mapping)
        displaysDue = displaysDue || shownDisplay.map { $0 != f.display.id } == true
        shownDisplay = f.display.id
        let changed = f.changedRect?.isEmpty != true
        if moving.moved(f) {  // the screen is still moving: words read for it would be old
            wordsToken += 1
            wordsState = .due
        }
        // What changed while stopped is not known later, so the list from before no longer holds.
        guard shouldRead else {
            if changed { lastTable = nil }
            return
        }
        queue(Pending(seq: f.seq, mapping: f.mapping, changed: changed))
    }

    /// An app came to the front: its menu goes out once, then its list.
    func activated(_ now: App?) {
        guard active, wholeScreen, let now, now.pid != Self.ownPID, now != app else { return }
        app = now
        dueMenu = nil
        emptyReads = 0
        let token = generation
        hop.after(Self.settle) { [self] in
            guard generation == token, app == now, session?.stopped == false else { return }
            look(at: now, token)
        }
    }

    private func look(at now: App, _ token: Int) {
        hop.off { [self] in
            now.running.map(WebAXSwitch.shared.activate)
            let items = readMenu(now).map { AXMenuItem(path: $0.path, keys: $0.keys, enabled: $0.enabled) }
            hop.back { [self] in
                guard generation == token, app == now, session?.stopped == false else { return }
                emit(EventType.axMenu, AXMenu(app: now.name, bundle: now.bundle, items: items))
                if let f = latest { queue(Pending(seq: f.seq, mapping: f.mapping, changed: true)) }
            }
        }
    }

    /// The engine has proved itself: the menu read before that goes out now.
    func trafficBegan() {
        guard active, let m = dueMenu else { return }
        dueMenu = nil
        emit(EventType.axMenu, m)
    }

    private func queue(_ p: Pending) {
        pending = Pending(seq: p.seq, mapping: p.mapping, changed: p.changed || pending?.changed == true)
        drain()
    }

    private func drain() {
        guard !reading, let p = pending, shouldRead else { return }
        guard let now = resolve() else { return pending = nil }
        guard !isPasswordStore(now) else { return nameOnly(now, p) }
        let tag = wholeScreen ? now : nil
        if let note = stillHolds(for: p, tag) {
            pending = nil
            return emit(EventType.axElements, note)
        }
        // The pause counts from the end of the last read and is at least as long as that read took.
        let pause = emptyReads == 0 ? gap : Self.emptyPauses[min(emptyReads, Self.emptyPauses.count) - 1]
        let wait = max(pause, lastTook) - (uptime() - lastEnd)
        guard wait <= 0 else { return wake(after: wait) }
        pending = nil
        reading = true
        let started = uptime()
        let token = generation
        hop.off { [self] in
            let found = readTable(now, p.mapping), title = readTitle(now)
            hop.back { [self] in
                reading = false
                lastEnd = uptime()
                lastTook = lastEnd - started
                if generation == token, shouldRead, !wholeScreen || currentApp() == now {
                    emptyReads = found.entries.isEmpty ? emptyReads + 1 : 0
                    publishTable(seq: p.seq, mapping: p.mapping, entries: found.entries, truncated: found.truncated, app: tag, title: title, nothing: found.nothing)
                    readAgainIfEmpty(p)
                }
                drain()
            }
        }
    }

    /// An empty list is read again by itself, on the newest frame, a little later each time, until something is listed
    /// (a browser's page can take a moment to wake) or `retryLimit` reads in a row found nothing.
    private func readAgainIfEmpty(_ p: Pending) {
        guard emptyReads > 0, emptyReads <= Self.retryLimit, pending == nil else { return }
        pending = Pending(seq: latest?.seq ?? p.seq, mapping: latest?.mapping ?? p.mapping, changed: true)
    }

    /// A password store is in front: only its name goes out, so the engine knows at once which app is in front and refuses its steps; no element is listed.
    private func nameOnly(_ now: App, _ p: Pending) {
        pending = nil
        emit(EventType.axElements, AXElements(table: tables.add([]), frameSeq: p.seq, frame: [p.mapping.shotW, p.mapping.shotH], elements: [], app: now.name, bundle: now.bundle))
    }

    /// "The table you have still holds", for a frame that did not change.
    private func stillHolds(for p: Pending, _ tag: App?) -> AXElements? {
        let size = [p.mapping.shotW, p.mapping.shotH]
        guard !p.changed, let last = lastTable, last.size == size, last.pid == tag?.pid else { return nil }
        return AXElements(table: last.id, frameSeq: p.seq, frame: size, elements: nil, unchanged: true)
    }

    private func wake(after wait: TimeInterval) {
        guard !waiting else { return }
        waiting = true
        hop.after(wait) { [self] in
            waiting = false
            drain()
        }
    }

    /// The app to read: the target of a session that has one, else the one in front.
    func resolve() -> App? {
        guard let s = session, let target = s.config.targetApp else { return currentApp() }
        let bound = s.config.isPrivate ? s.capturer?.bound : nil
        return s.config.isPrivate && bound == nil ? nil : App(AXSearch.app(target: target, bound: bound))
    }

    /// The app he works in. Freefall's own window in front does not change it.
    func currentApp() -> App? {
        if let f = systemFront(), f.pid != Self.ownPID { return f }
        return app
    }

    /// The display list, once, after the frames moved to another display (the brain learns displays only from `session.create`).
    func takeDisplays() -> [DisplayInfo]? {
        defer { displaysDue = false }
        return displaysDue ? Displays.all().map(Displays.info) : nil
    }

    // MARK: tables

    func publishTable(seq: UInt32, mapping: Mapping, entries: [ElementEntry<AXNode>], truncated: Bool, app: App? = nil, title: String? = nil,
                      nothing: NothingListed? = nil) {
        var fresh = true
        defer { wordsDue(WordsAsk(entries: entries, mapping: mapping, app: app), fresh: fresh) }
        let size = [mapping.shotW, mapping.shotH]
        // Words read before the screen last moved may be gone: a list that carries them is not said to still hold.
        if let last = lastTable, last.size == size, last.pid == app?.pid, ElementOrdering.sameTable(last.entries, entries),
           wordsState == .done || wordsOn?.id != last.id {
            fresh = false
            return emit(EventType.axElements, AXElements(table: last.id, frameSeq: seq, frame: size, elements: nil, unchanged: true))
        }
        let id = tables.add(entries)
        lastTable = (id, app?.pid, entries, size)
        emit(EventType.axElements, AXElements(table: id, frameSeq: seq, frame: size, elements: entries.map(\.info),
                                              truncated: truncated ? true : nil, app: app?.name, bundle: app?.bundle, title: title.map(ElementReader.oneLine),
                                              nothingListed: entries.isEmpty ? nothing : nil))
    }

    /// The element `press #n` means, or nil when its table is gone or, on the whole screen, its app is no longer the one in front.
    func entry(table: String, n: Int) -> ElementEntry<AXNode>? {
        guard let e = tables.lookup(table: table, n: n) else { return nil }
        return wholeScreen && currentApp()?.pid != e.snapshot.pid ? nil : e
    }

    /// True when no other element of the current table has this one's role and name (a named, unique control may be pressed after it moved).
    func isOnlyOne(_ e: ElementEntry<AXNode>, n: Int, table: String) -> Bool {
        guard let last = lastTable, last.id == table, !e.snapshot.name.isEmpty else { return false }
        return !last.entries.contains { $0.info.n != n && $0.snapshot.role == e.snapshot.role && $0.snapshot.name == e.snapshot.name }
    }

    // MARK: words

    /// Words are read only while Freefall is on and shares the whole screen; Private mode always has a target app.
    var readsWords: Bool { active && wholeScreen && session?.stopped == false }

    /// A table went out. When the app's list is thin, its words are read once the screen has been quiet for a moment.
    private func wordsDue(_ ask: WordsAsk, fresh: Bool) {
        guard readsWords, fresh || wordsState == .due, !isPasswordApp(ask.app),
              !ScreenWords.isRich(ask.entries.map(\.info), frameHeight: ask.mapping.shotH) else { return }
        wordsToken += 1
        wordsState = .waiting
        let token = wordsToken
        hop.after(Self.wordsQuiet) { [self] in
            guard token == wordsToken, readsWords, currentApp() == ask.app else { return }
            var ask = ask
            ask.seq = latest?.seq
            takePicture { [self] picture in
                guard let picture else { return }
                hop.back { [self] in
                    guard token == wordsToken else { return }
                    wordsState = .done
                    ask.image = picture.image
                    wordsFor = ask
                    words.offer(picture, listed: ask.entries.map(\.info), settled: true)
                }
            }
        }
    }

    /// No words are read in a password app; an engine that did not say which they are does not stop the reading.
    private func isPasswordApp(_ app: App?) -> Bool { passwordApps.map { Selection.isPasswordApp(app?.name, $0) } ?? false }

    /// A password store (not the system's own apps) is in front: no picture and no list of it goes out. Safe off the main thread.
    func passwordAppInFront() -> Bool { isPasswordStore(systemFront()) }

    private func isPasswordStore(_ app: App?) -> Bool {
        guard let name = app?.name, let list = passwordApps else { return false }
        return Selection.isPasswordApp(name, list.filter { !Self.system.contains($0) })
    }

    /// The reader found `found` in `picture`: the table goes out again with them after the app's own elements,
    /// unless the list or the screen moved on meanwhile.
    private func wordsRead(_ picture: ScreenWordsReader.Picture, _ found: [AXElementInfo]) {
        guard let ask = wordsFor, ask.image === picture.image else { return }
        wordsFor = nil  // the picture is not kept
        guard readsWords, let app = ask.app, currentApp() == app, let seq = ask.seq,
              latest?.mapping == picture.mapping, let last = lastTable, ElementOrdering.sameTable(last.entries, ask.entries) else { return }
        let owner = windowOwners()
        let own = ask.entries.map(\.info)
        let joined = WordsJoin.numbered(found.filter { WordsJoin.onWindow(WordsJoin.probes($0, picture.mapping), of: app.pid, owner) }, after: own)
        guard !joined.isEmpty, wordsOn?.id != last.id || wordsOn?.found != joined else { return }
        let id = tables.add(ask.entries)
        lastTable = (id, last.pid, ask.entries, last.size)
        wordTables = wordTables.filter { tables.order.contains($0.key) }
        wordTables[id] = WordTable(seq: seq, mapping: picture.mapping, pid: app.pid, words: Dictionary(uniqueKeysWithValues: joined.compactMap { w in w.n.map { ($0, w) } }))
        wordsOn = (id, joined)
        emit(EventType.axElements, AXElements(table: id, frameSeq: seq, frame: last.size, elements: own + joined, app: app.name, bundle: app.bundle))
    }

    /// The word `press #n` means, or nil when `n` is not a word of that table or its app is no longer the one in front.
    func word(table: String, n: Int) -> WordTarget? {
        guard let t = wordTables[table], let w = t.words[n], currentApp()?.pid == t.pid else { return nil }
        return WordTarget(seq: t.seq, mapping: t.mapping, pid: t.pid, x: w.x + w.w / 2, y: w.y + w.h / 2, probes: WordsJoin.probes(w, t.mapping))
    }

    /// Where `companion.aim` sends the companion, in global points; nil lets it go.
    func aimPoint(_ aim: CompanionAim) -> CGPoint? {
        guard let t = aim.table, let n = aim.n, let c = tables.lookup(table: t, n: n)?.snapshot.center else { return nil }
        return CGPoint(x: c.x, y: c.y)
    }

    /// What is on screen by name, at most 100, for the ear to hear them right.
    var names: [String] {
        var seen = Set<String>()
        let all = (lastTable?.entries ?? []).compactMap { e in
            [e.info.title, e.info.label, e.info.placeholder].lazy.compactMap { $0 }.first { !$0.isEmpty && $0.count <= 40 }
        }
        return Array(all.filter { seen.insert($0.lowercased()).inserted }.prefix(100))
    }

    // MARK: stopping

    /// Releases held input on `queue` and tells `done`, on the main thread, what it released. A queue stuck behind an app
    /// that does not answer must not hold the stop up: after `grace` seconds `done` runs with nothing and the release still happens.
    static func release(on queue: DispatchQueue, grace: TimeInterval = 0.25, _ work: @escaping () -> [String],
                        done: @escaping ([String]) -> Void) {
        var told = false
        queue.async {
            let names = work()
            DispatchQueue.main.async {
                guard !told else { return }
                told = true
                done(names)
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + grace) {
            guard !told else { return }
            told = true
            done([])
        }
    }
}

extension ClientSession {
    /// Freefall is on: a faster capture, the front app's list and menu go out, web accessibility is switched on.
    /// Off: all of that stops and is put back.
    public func setActive(_ on: Bool) { front.setActive(on) }

    /// Words he has said so far (`final` when they are settled), with where the pointer is.
    public func hear(utterance: String, text: String, final: Bool) {
        guard !stopped else { return }
        let p = Displays.pointer
        let app = front.resolve()
        let c = final ? Selection.gather(for: text, from: LiveSelection(pid: app?.pid), app: app?.name, passwordApps: front.passwordApps) : nil
        send(EventType.inputSpeech, InputSpeech(utterance: utterance, text: text, final: final,
                                                pointer: .init(x: Double(p.x).rounded(), y: Double(p.y).rounded()),
                                                selected: c?.selected, clipboard: c?.clipboard, cut: c?.cut, withheld: c?.withheld))
    }

    /// Names on screen, from the newest list, to hear them right.
    public var namesOnScreen: [String] { front.names }
}
