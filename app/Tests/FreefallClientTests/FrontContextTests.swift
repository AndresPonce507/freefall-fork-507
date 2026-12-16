import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// The front app's list and menu going to the brain, and what is kept to act on them. Offline: the Mac is a fake.
@Suite(.serialized) struct FrontContextTests {
    typealias App = FrontContext.App
    static let mail = App(pid: 100, name: "Mail", bundle: "com.apple.mail")
    static let notes = App(pid: 200, name: "Notes", bundle: "com.apple.Notes")
    static let mapping = Mapping(shotW: 1000, shotH: 500, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 500, scale: 1))

    final class Mac {
        var front: App? = FrontContextTests.mail
        var menus: [String] = [], tables: [String] = [], sent: [(type: String, payload: any Encodable)] = []
    }

    func rig(_ cfg: SessionConfig = SessionConfig()) -> (ClientSession, Mac) {
        let s = ClientSession(config: cfg), mac = Mac()
        s.front.hop = .inline
        s.front.watchesWorkspace = false
        s.front.gap = 0
        s.front.systemFront = { mac.front }
        s.front.readMenu = { mac.menus.append($0.name); return [MenuCommand(path: ["File", "New"], keys: "cmd+n", enabled: true)] }
        s.front.readTitle = { _ in nil }
        s.front.readTable = { app, _ in mac.tables.append(app.name); return ([Self.entry(1, "Reply", pid: app.pid)], false, nil) }
        s.front.emit = { mac.sent.append(($0, $1)) }
        return (s, mac)
    }

    static func entry(_ n: Int, _ title: String, pid: Int32) -> ElementEntry<AXNode> {
        ElementEntry(info: AXElementInfo(role: "AXButton", title: title, x: 10 * n, y: 10, w: 8, h: 8, n: n), actionable: true,
                     snapshot: ElementSnapshot(role: "AXButton", name: title, frame: [Double(10 * n), 10, 8, 8], enabled: true, pid: pid),
                     ref: AXNode.application(pid: pid))
    }

    func frame(_ seq: UInt32, display: UInt32 = 1, changed: [Int] = [0, 0, 10, 10], ts: Double? = nil) -> CapturedFrame {
        var d = Self.mapping.display
        d.id = display
        return CapturedFrame(jpeg: Data(), seq: seq, ts: ts ?? Double(seq), width: 1000, height: 500, display: d, changedRect: changed)
    }

    @Test func nothingIsReadOrSentWhileFreefallIsOff() {
        let (s, mac) = rig()
        s.front.sent(frame(1))
        s.front.activated(Self.notes)
        #expect(mac.menus.isEmpty && mac.tables.isEmpty && mac.sent.isEmpty)
        // Turned off in the middle of a read: what it found is not sent.
        var late: [() -> Void] = []
        s.front.hop = .init(off: { $0() }, back: { late.append($0) }, after: { $1() })
        s.setActive(true)
        #expect(mac.menus == ["Mail"])
        s.setActive(false)
        while !late.isEmpty { late.removeFirst()() }
        #expect(mac.sent.isEmpty)
    }

    @Test func aNewFrontAppSendsItsMenuOnceAndItsList() throws {
        let (s, mac) = rig()
        s.front.sent(frame(1))
        s.setActive(true)
        mac.front = Self.notes
        s.front.activated(Self.notes)
        s.front.activated(Self.notes)  // the same app again: nothing new
        #expect(mac.sent.map(\.type) == ["ax.menu", "ax.elements", "ax.menu", "ax.elements"])
        let menu = try #require(mac.sent[2].payload as? AXMenu)
        #expect(menu.app == "Notes" && menu.bundle == "com.apple.Notes" && menu.items == [AXMenuItem(path: ["File", "New"], keys: "cmd+n", enabled: true)])
        let list = try #require(mac.sent[3].payload as? AXElements)
        #expect(list.app == "Notes" && list.bundle == "com.apple.Notes" && list.elements?.first?.title == "Reply" && list.frame_seq == 1)
        // The frames moving to another display: the display list is sent again, once.
        #expect(s.front.takeDisplays() == nil)
        s.front.sent(frame(2, display: 2))
        #expect(s.front.takeDisplays() != nil && s.front.takeDisplays() == nil)
    }

    @Test func theFrontWindowTitleGoesOutWithEachFullListOnOneLine() throws {
        let (s, mac) = rig()
        s.front.readTitle = { _ in "Inbox\n(3)\u{7}– Gmail" }
        s.front.sent(frame(1))
        s.setActive(true)
        let list = try #require(mac.sent.last?.payload as? AXElements)
        #expect(list.elements != nil && list.title == "Inbox (3) – Gmail")
    }

    @Test func anElementOfAnAppThatIsNoLongerInFrontIsRefused() throws {
        let (s, mac) = rig()
        s.front.sent(frame(1))
        s.setActive(true)
        let id = try #require((mac.sent.last?.payload as? AXElements)?.table)
        #expect(s.front.entry(table: id, n: 1) != nil)
        mac.front = Self.notes
        #expect(s.front.entry(table: id, n: 1) == nil)
        mac.front = App(pid: ProcessInfo.processInfo.processIdentifier, name: "Freefall")  // its own window: Mail is still the app he works in
        #expect(s.front.entry(table: id, n: 1) != nil)
    }

    @Test func aFrameFromFiveSecondsOfBurstsAgoIsStillKnown() {
        var frames = FrameMappings()
        for i in 0...125 { frames.record(seq: UInt32(i), ts: Double(i) * 0.04, mapping: Self.mapping) }
        #expect(frames[0] == Self.mapping && frames[125] == Self.mapping)
        frames.record(seq: 126, ts: 10.5, mapping: Self.mapping)
        #expect(frames[0] == nil && frames[126] == Self.mapping)
        #expect(ElementTableStore<Int>().capacity == 32)
    }

    @Test func theElementWithTheCursorIsMarked() {
        let items = [Self.entry(1, "To", pid: 1), Self.entry(2, "Subject", pid: 2), Self.entry(3, "Send", pid: 3)]
        let marked = ElementOrdering.marking(items) { CFEqual($0.element, items[1].ref.element) }
        #expect(marked.map(\.info.focused) == [nil, true, nil])
        #expect(ElementOrdering.numbered(marked.reversed()).0.first { $0.info.focused == true }?.info.title == "Subject")
    }

    /// `press #1` on Mail's list in a whole-screen dry run, with `front` in front by the time it runs: the error, if any.
    @MainActor func press(whileInFront front: pid_t) async throws -> String? {
        var cfg = SessionConfig()
        cfg.mode = .dryRun
        let (s, mac) = rig(cfg)
        s.front.sent(frame(1))
        s.setActive(true)
        s.simulation.frontmostPID = { front }
        var done: [ExecOutcome] = []
        s.events.commandDone = { _, out in done.append(out) }
        let table = try #require((mac.sent.last?.payload as? AXElements)?.table)
        s.queue = [WireCommand(cmdID: "c1", line: "press #1", mode: "dry-run", element: .init(table: table, n: 1))]
        s.pump()
        let end = Date().addingTimeInterval(2)
        while done.isEmpty && Date() < end { try? await Task.sleep(nanoseconds: 10_000_000) }
        return try #require(done.first).error
    }

    @MainActor @Test func aPressOnAnElementOfTheFrontAppsListReachesThatApp() async throws {
        // It gets as far as reading the element (the fake pid has none), also with Freefall's own window in front.
        #expect(try await press(whileInFront: 100) == "stale_target")
        #expect(try await press(whileInFront: ProcessInfo.processInfo.processIdentifier) == "stale_target")
    }

    @MainActor @Test func aPressIsRefusedWhenAnotherAppIsInFrontByThen() async throws {
        #expect(try await press(whileInFront: 999) == "off_target_element")
    }

    @Test func aScreenThatChangedDuringAStopIsReadAgain() {
        let (s, mac) = rig()
        s.front.sent(frame(1))
        s.setActive(true)
        s.userStop()
        s.front.sent(frame(2))  // he scrolls while stopped
        s.resumeInput()
        s.front.sent(frame(3, changed: []))
        #expect(mac.tables == ["Mail", "Mail"])
    }

    @Test func aSlowAppIsNotReadWithoutAPause() {
        let (s, mac) = rig()
        var t = 0.0, waits: [TimeInterval] = []
        s.front.gap = 0.15
        s.front.uptime = { t }
        s.front.readTable = { app, _ in mac.tables.append(app.name); t += 0.4; return ([Self.entry(1, "Reply", pid: app.pid)], false, nil) }
        s.front.hop = .init(off: { $0() }, back: { $0() }, after: { delay, _ in waits.append(delay) })
        s.setActive(true)
        s.front.sent(frame(1))
        s.front.sent(frame(2))  // right after a read that took 0.4 s
        #expect(mac.tables.count == 1 && waits.last == 0.4)
    }

    @Test func aVideoAlreadyPlayingDoesNotStopTheWordsBeingRead() {
        var moving = MovingAreas()
        let video = [0, 0, 400, 300]
        let started = [1, 2, 3].map { moving.moved(frame($0, changed: video, ts: Double($0) * 0.25)) }  // it started: the words wait for it
        let playing = moving.moved(frame(4, changed: video, ts: 1))  // still playing: the words may be read
        let dialog = moving.moved(frame(5, changed: [600, 20, 200, 120], ts: 1.25))  // a dialog elsewhere
        #expect(started.allSatisfy { $0 } && !playing && dialog)
    }

    @Test func contentThatReplacesAOneTimeChangeIsNews() {
        var moving = MovingAreas()
        let skeleton = moving.moved(frame(1, changed: [0, 0, 400, 300], ts: 1))  // a pane drew once
        let content = moving.moved(frame(2, changed: [10, 10, 200, 100], ts: 1.25))  // its real content
        #expect(skeleton && content)
    }
}
