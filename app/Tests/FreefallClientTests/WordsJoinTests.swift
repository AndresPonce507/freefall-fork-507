import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// The words read off the screen joined to the front app's list, and pressed like a click. Offline: the screen and the
/// reader are fakes, nothing is captured and nothing is posted.
@Suite(.serialized) struct WordsJoinTests {
    static let mail = FrontContext.App(pid: 100, name: "Mail", bundle: "com.apple.mail")
    static let mapping = Mapping(shotW: 1000, shotH: 500, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 500, scale: 1))
    static let word = AXElementInfo(role: "AXStaticText", title: "Continue", x: 400, y: 200, w: 60, h: 14)

    final class Mac {
        var sent: [AXElements] = []
        var pictures = 0, reads = 0
        var words = [WordsJoinTests.word]
        var timers: [(TimeInterval, () -> Void)] = []  // kept by a `timed` rig until `tick` fires the ones due
    }

    static func button(_ n: Int, y: Int) -> ElementEntry<AXNode> {
        ElementEntry(info: AXElementInfo(role: "AXButton", title: "Item \(n)", x: 10, y: y, w: 60, h: 20, n: n), actionable: true,
                     snapshot: ElementSnapshot(role: "AXButton", name: "Item \(n)", frame: [10, Double(y), 60, 20], enabled: true, pid: 100),
                     ref: AXNode.application(pid: 100))
    }

    /// The app lists `entries`; the fake screen holds one picture and one word, on Mail's own window.
    @MainActor func rig(_ cfg: SessionConfig = SessionConfig(), entries: [ElementEntry<AXNode>], timed: Bool = false) -> (ClientSession, Mac) {
        let s = ClientSession(config: cfg), mac = Mac()
        s.front.hop = .init(off: { $0() }, back: { work in DispatchQueue.main.async { work() } },
                            after: timed ? { mac.timers.append(($0, $1)) } : { $1() })
        s.front.windowOwners = { { _ in .app(100) } }
        s.front.watchesWorkspace = false
        s.front.gap = 0
        s.front.systemFront = { Self.mail }
        s.front.readMenu = { _ in [] }
        s.front.readTable = { _, _ in (entries, false, nil) }
        s.front.emit = { _, payload in if let t = payload as? AXElements { mac.sent.append(t) } }
        s.front.takePicture = { done in
            mac.pictures += 1
            let ctx = CGContext(data: nil, width: 4, height: 4, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
            done(.init(image: ctx.makeImage()!, mapping: Self.mapping))
        }
        s.front.readWords = { _, _ in mac.reads += 1; return mac.words }
        s.front.sent(Self.frame(1, [0, 0, 10, 10]))
        return (s, mac)
    }

    static func frame(_ seq: UInt32, _ changed: [Int]) -> CapturedFrame {
        CapturedFrame(jpeg: Data(), seq: seq, ts: Double(seq), width: 1000, height: 500, display: mapping.display, changedRect: changed)
    }

    /// Lets the hops land and fires the timers of a `timed` rig that fall due before the next frame, `gap` seconds on.
    @MainActor func tick(_ mac: Mac, before gap: TimeInterval) async {
        for _ in 0..<2 {
            try? await Task.sleep(nanoseconds: 50_000_000)
            while let i = mac.timers.firstIndex(where: { $0.0 < gap }) { mac.timers.remove(at: i).1() }
        }
        try? await Task.sleep(nanoseconds: 50_000_000)
    }

    @MainActor func wait(_ done: () -> Bool) async {
        let end = Date().addingTimeInterval(2)
        while !done() && Date() < end { try? await Task.sleep(nanoseconds: 10_000_000) }
    }

    @MainActor @Test func aThinListGetsItsWordsAfterItsOwnAndAGoodListIsNeverRead() async throws {
        let (s, mac) = rig(entries: [Self.button(1, y: 100)])
        s.setActive(true)
        await wait { mac.sent.count >= 2 }
        let joined = try #require(mac.sent.last)
        #expect(joined.elements?.map(\.title) == ["Item 1", "Continue"] && joined.elements?.map(\.n) == [1, 2])
        #expect(joined.elements?.map(\.read) == [nil, true] && joined.table != mac.sent.first?.table)
        #expect(mac.reads == 1 && mac.pictures == 1)

        let good = (1...8).map { Self.button($0, y: 40 * $0) }  // eight named buttons spread over the frame: the app's list is enough
        let (t, quiet) = rig(entries: good)
        t.setActive(true)
        await wait { quiet.sent.count >= 1 }
        try? await Task.sleep(nanoseconds: 200_000_000)
        #expect(quiet.sent.last?.elements?.count == 8 && quiet.reads == 0 && quiet.pictures == 0)
    }

    @MainActor func press(_ s: ClientSession, table: String, n: Int, id: String) async -> ExecOutcome? {
        var done: [ExecOutcome] = []
        s.events.commandDone = { _, out in done.append(out) }
        s.queue = [WireCommand(cmdID: id, line: "press #\(n)", mode: "dry-run", element: .init(table: table, n: n))]
        s.pump()
        await wait { !done.isEmpty }
        return done.first
    }

    @MainActor @Test func pressingAWordClicksItsMiddleAndIsRefusedWhenThatPartOfTheScreenChanged() async throws {
        var cfg = SessionConfig()
        cfg.mode = .dryRun
        let (s, mac) = rig(cfg, entries: [Self.button(1, y: 100)])
        s.simulation.frontmostPID = { 100 }
        s.simulation.ownerAt = { _ in .app(100) }
        s.history.record(seq: 1, ts: 1, changedRect: [0, 0, 10, 10])
        s.setActive(true)
        await wait { mac.sent.count >= 2 }
        let table = try #require(mac.sent.last?.table)

        let clicked = try #require(await press(s, table: table, n: 2, id: "c1"))
        #expect(clicked.ok && clicked.planned.contains { $0.kind == .mouseDown && $0.x == 430.5 && $0.y == 207.5 })

        s.front.systemFront = { FrontContext.App(pid: 999, name: "Notes") }
        #expect(await press(s, table: table, n: 2, id: "c2")?.error == "stale_target")  // another app in front
        s.front.systemFront = { Self.mail }

        s.history.record(seq: 2, ts: 2, changedRect: [900, 400, 50, 50])  // far from the word: still fine
        #expect(await press(s, table: table, n: 2, id: "c3")?.ok == true)
        s.history.record(seq: 3, ts: 3, changedRect: [420, 190, 30, 30])  // around it
        #expect(await press(s, table: table, n: 2, id: "c4")?.error == "stale_target")
    }

    @MainActor @Test func nothingIsReadWhileOffOrInPrivateMode() async throws {
        let (s, mac) = rig(entries: [Self.button(1, y: 100)])
        s.front.publishTable(seq: 1, mapping: Self.mapping, entries: [Self.button(1, y: 100)], truncated: false, app: Self.mail)
        s.front.publishTable(seq: 1, mapping: Self.mapping, entries: [], truncated: false, app: Self.mail)
        try? await Task.sleep(nanoseconds: 100_000_000)
        #expect(mac.pictures == 0 && mac.reads == 0)  // off

        var cfg = SessionConfig()
        cfg.captureMode = .app
        cfg.targetApp = "Mail"
        let (p, hidden) = rig(cfg, entries: [])
        p.setActive(true)
        p.front.publishTable(seq: 1, mapping: Self.mapping, entries: [Self.button(1, y: 100)], truncated: false, app: Self.mail)
        try? await Task.sleep(nanoseconds: 100_000_000)
        #expect(hidden.pictures == 0 && hidden.reads == 0)
        #expect(p.front.readsWords == false)
    }

    @MainActor @Test func aWordOnAnotherAppsWindowIsNeitherListedNorClicked() async throws {
        let (a, over) = rig(entries: [Self.button(1, y: 100)])
        a.front.windowOwners = { { _ in .app(555) } }  // Messages lies over the word, Mail is still in front
        a.setActive(true)
        await wait { over.reads == 1 }
        try? await Task.sleep(nanoseconds: 100_000_000)
        #expect(over.sent.allSatisfy { $0.elements?.contains { $0.read == true } != true })

        var cfg = SessionConfig()
        cfg.mode = .dryRun
        let (s, mac) = rig(cfg, entries: [Self.button(1, y: 100)])
        s.simulation.frontmostPID = { 100 }
        s.simulation.ownerAt = { _ in .app(100) }
        s.history.record(seq: 1, ts: 1, changedRect: [0, 0, 10, 10])
        s.setActive(true)
        await wait { mac.sent.count >= 2 }
        let table = try #require(mac.sent.last?.table)
        s.simulation.ownerAt = { $0.x > 440 ? .app(555) : .app(100) }  // a window came over the word's right end: the edge of two
        #expect(await press(s, table: table, n: 2, id: "c1")?.error?.hasPrefix("off_target") == true)
        s.simulation.ownerAt = { _ in .app(100) }
        #expect(await press(s, table: table, n: 2, id: "c2")?.ok == true)
    }

    @MainActor @Test func wordsThatLeftTheScreenLeaveTheListAndAMovingScreenIsNeverRead() async throws {
        let (s, mac) = rig(entries: [Self.button(1, y: 100)])
        s.setActive(true)
        await wait { mac.sent.contains { $0.elements?.contains { $0.read == true } == true } }
        mac.words = []  // the dialog with "Continue" closed
        s.front.sent(Self.frame(2, [380, 180, 120, 60]))
        try? await Task.sleep(nanoseconds: 300_000_000)
        #expect(mac.sent.last?.unchanged != true && mac.sent.last?.elements?.contains { $0.title == "Continue" } == false)

        let (v, video) = rig(entries: [Self.button(1, y: 100)], timed: true)
        v.setActive(true)
        let gap = 1 / CaptureOptions().maxFPS
        await tick(video, before: gap)
        for seq in UInt32(2)...5 {
            v.front.sent(Self.frame(seq, [300, 100, 400, 300]))  // every frame changes the video's area
            await tick(video, before: gap)
        }
        #expect(video.pictures == 0)
    }

    @MainActor @Test func aSessionClosedWhileItsWordsAreReadDoesNotCrash() async throws {
        weak var gone: FrontContext?
        do {
            let s = ClientSession(config: SessionConfig())
            gone = s.front
            let ctx = CGContext(data: nil, width: 4, height: 4, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
            s.front.readWords = { _, _ in Thread.sleep(forTimeInterval: 0.3); return [] }
            for _ in 0..<2 {  // the second waits for the first
                s.front.words.offer(.init(image: ctx.makeImage()!, mapping: Self.mapping), listed: [], settled: true)
            }
        }
        try? await Task.sleep(nanoseconds: 600_000_000)
        #expect(gone == nil)
    }
}
