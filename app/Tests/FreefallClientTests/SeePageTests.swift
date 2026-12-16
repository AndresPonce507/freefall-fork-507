import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// A browser page that lists nothing is found another way and read again. Offline: the Mac and the flags are fakes.
@Suite(.serialized) struct SeePageTests {
    let base = FrontContextTests()

    /// Frames and waits by hand: `fire` runs the oldest wait after moving the clock by its length.
    final class Clock {
        var now = 0.0, waits: [(after: Double, work: () -> Void)] = []
        func fire() { let w = waits.removeFirst(); now += w.after + 0.001; w.work() }
    }

    func rig(reads: @escaping (Int) -> Bool) -> (ClientSession, FrontContextTests.Mac, Clock, reads: () -> Int) {
        let (s, mac) = base.rig()
        let clock = Clock()
        var count = 0
        s.front.hop = .init(off: { $0() }, back: { $0() }, after: { d, w in clock.waits.append((d, w)) })
        s.front.uptime = { clock.now }
        mac.front = FrontContextTests.App(pid: 100, name: "System Settings")
        s.front.passwordApps = ["systemsettings"]  // keeps the screen-words reader out of it; a system app, so its list still goes
        s.front.readTable = { app, _ in
            count += 1
            let found = reads(count)
            return (found ? [FrontContextTests.entry(1, "Industries", pid: app.pid)] : [], false,
                    found ? nil : NothingListed(windows: 2, roots: 1, read: 14, offDisplay: 3, covered: 1, unnamed: 2, seconds: 0.04))
        }
        s.front.sent(base.frame(1))
        s.setActive(true)
        clock.fire()  // the settle pause after the app came to the front
        return (s, mac, clock, { count })
    }

    func lists(_ mac: FrontContextTests.Mac) -> [AXElements] { mac.sent.compactMap { $0.payload as? AXElements } }

    @Test func anEmptyListIsReadAgainWithoutAScreenChange() {
        let (s, mac, clock, count) = rig { $0 >= 4 }
        defer { withExtendedLifetime(s) {} }
        var pauses: [Double] = []
        while !clock.waits.isEmpty { pauses.append(clock.waits[0].after); clock.fire() }
        #expect(pauses.map { ($0 * 10).rounded() / 10 } == [0.2, 0.4, 0.8])  // grows, stops at the first list
        #expect(count() == 4 && lists(mac).last?.elements?.first?.title == "Industries")
        #expect(lists(mac).first?.nothing_listed?.read == 14 && lists(mac).last?.nothing_listed == nil)  // an empty list says why, a full one does not
        // An app that never lists anything is not read for ever.
        let (s2, _, never, readsNever) = rig { _ in false }
        defer { withExtendedLifetime(s2) {} }
        for _ in 0..<50 where !never.waits.isEmpty { never.fire() }  // bounded, so a missing cap fails instead of hanging
        #expect(readsNever() == FrontContext.retryLimit + 1)  // the first read and its retries
    }

    @Test func aBrowserWithNoWindowsListedIsReadFromItsFocusedWindow() {
        let role = [0: "AXApplication", 1: "AXWebArea", 2: "AXGroup", 3: "AXLink", 4: "AXWindow"]
        func pick(_ listed: [Int], _ focused: Int?, up: [Int: Int]) -> [Int] {
            AXRoots.pick(listed, focused: focused, role: { role[$0] ?? "" }, parent: { up[$0] })
        }
        #expect(pick([0], 3, up: [3: 2, 2: 1, 1: 4]) == [4])  // the window the focused link sits in, never the app
        #expect(pick([0], 3, up: [3: 2, 2: 1]) == [1])  // no window above it: its web area
        #expect(pick([0], nil, up: [:]) == [] && pick([4, 0], 3, up: [3: 2]) == [4])
    }

    @Test func theWebSwitchIsPressedAgainWhenABrowserListsNothing() {
        var flag: [pid_t: Bool] = [7: true, 8: true], writes: [Bool] = []
        let web = WebAXSwitch(flags: AXFlags(read: { pid, _ in flag[pid] }, write: { pid, _, v in flag[pid] = v; writes.append(v); return true }))
        #expect(WebAccessibility.listsNothing([]) && WebAccessibility.listsNothing(["AXMenuItem"]) && !WebAccessibility.listsNothing(["AXLink"]))
        #expect(web.nudgeLocked(pid: 7, kind: .chromium) && writes == [false, true] && flag[7] == true)  // off then on: left on, as found
        #expect(!web.nudgeLocked(pid: 7, kind: .chromium) && writes.count == 2)  // once while it stays in front
        #expect(!web.nudgeLocked(pid: 8, kind: .native) && writes.count == 2)
        web.restore()
        #expect(flag[7] == true && writes.count == 2)  // a flag that was on is never switched off
        #expect(web.nudgeLocked(pid: 7, kind: .chromium) && writes.count == 4)  // freefall came back on: a new activation
    }

    func row(_ pid: Int, _ layer: Int, _ r: CGRect) -> [String: Any] {
        [kCGWindowOwnerPID as String: NSNumber(value: pid), kCGWindowLayer as String: NSNumber(value: layer), kCGWindowAlpha as String: NSNumber(value: 1.0),
         kCGWindowBounds as String: ["X": r.minX, "Y": r.minY, "Width": r.width, "Height": r.height] as [String: CGFloat]]
    }

    /// Chrome full screen, then what sits above it: a display-sized Dock overlay (layer 20) must not hide the page.
    @Test func a_display_sized_dock_window_does_not_hide_the_page() {
        let screen = CGRect(x: 0, y: 0, width: 1512, height: 982)
        let chrome = row(42, 0, screen)
        let rows = [row(9, 24, CGRect(x: 0, y: 0, width: 1512, height: 33)),  // menu bar strip
                    row(7, 20, screen),  // the Dock's overlay
                    row(5, 3, CGRect(x: 100, y: 100, width: 300, height: 200)),  // a floating panel
                    row(7, 20, CGRect(x: 500, y: 920, width: 500, height: 60)),  // the Dock bar itself
                    chrome]
        func hides(_ x: Double, _ y: Double, _ rows: [[String: Any]], dock: Bool = true) -> Bool {
            let stack = AXSearch.windowStack(screen: screen, rows: rows, isOverlayOwner: { dock && $0 == 7 })
            return ElementVisibility.hides(stack, point: CGPoint(x: x, y: y), surface: screen, pid: 42, windows: [screen])
        }
        #expect(!hides(700, 500, rows))  // the page is listed
        #expect(hides(700, 10, rows) && hides(200, 200, rows) && hides(700, 950, rows))  // menu bar, panel and Dock bar still hide
        #expect(hides(700, 500, [row(8, 20, screen), chrome]))  // another app's display-sized window is a real cover
        #expect(hides(700, 500, [rows[1], chrome], dock: false))  // and so is one that is not the Dock's
    }

    @Test func the_log_line_says_why_nothing_was_listed() {
        typealias R = AXReading<Int>
        let v = VisibleTests()
        let screen = CGRect(x: 0, y: 0, width: 500, height: 250)
        let tree: [Int: R] = [0: v.node("AXWindow", "", screen, children: [1, 2, 3, 4]), 1: v.node("AXButton", "Secret title", CGRect(x: 600, y: 10, width: 40, height: 20)),
                              2: v.node("AXButton", "Covered", CGRect(x: 100, y: 10, width: 40, height: 20)), 3: v.node("AXButton", "", CGRect(x: 10, y: 10, width: 40, height: 20))]
        let tally = AXWalkTally()
        let other = StackWindow(rect: CGRect(x: 90, y: 0, width: 80, height: 60), pid: 1)
        let limits = AXWalkLimits(limit: 300, maxNodes: 4000, seconds: 100, screen: screen, stack: [other], pid: 42, windows: [screen], tally: tally)
        _ = AXWalk.run(roots: [0], limits: limits, now: { 0 }, read: { tree[$0] }, list: { _, _ in 1 })  // node 4 is not answered
        let line = AXSearch.nothingListedNote(app: "com.google.Chrome", front: true, windowsFound: 3, roots: 1, tally: tally, took: 0.04)
        #expect(line == "nothing listed: app=com.google.Chrome front=true axWindows=3 roots=1 read=4 offDisplay=1 covered=1 unnamed=1 took=0.04s")
        #expect(!line.contains("Secret") && !line.contains("Covered"))
    }

    /// The mouse pointer's own window (Window Server, the cursor level) never blocks; a panel of another app at the same spot does.
    @Test func a_scroll_where_the_pointer_is_goes_through() {
        let cursor = Int(CGWindowLevelForKey(.cursorWindow)), at = CGRect(x: 100, y: 100, width: 28, height: 28)
        let chrome = row(42, 0, CGRect(x: 0, y: 0, width: 1512, height: 982)), pointer = row(3, cursor, at), panel = row(5, 3, at)
        let scroll = [OSEvent(.scroll, x: 110, y: 110)]
        func blocked(_ rows: [[String: Any]]) -> Bool {
            let stack = Executor.clickStack(rows, target: 42, own: 1, ownClickThrough: [], ownTakingClicks: [])
            return CaptureSource.offTarget(scroll, stack: stack, pointer: (0, 0)) != nil
        }
        #expect(!blocked([pointer, chrome]) && blocked([pointer, panel, chrome]))
        #expect(Apps.ownerAt(CGPoint(x: 110, y: 110), in: [pointer, chrome]) == .app(42))
        #expect(Apps.ownerAt(CGPoint(x: 110, y: 110), in: [pointer, panel, chrome]) == .blocked(nil))
        #expect(AXSearch.windowStack(screen: .zero, rows: [pointer, chrome], isOverlayOwner: { _ in false }).map(\.pid) == [42])
    }
}
