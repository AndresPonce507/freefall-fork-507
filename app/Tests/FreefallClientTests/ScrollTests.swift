import CoreGraphics
import Testing
@testable import FreefallClient
@testable import FreefallCore

// Fakes only: a RecordingPoster and a made-up page behaving like Bloomberg's in Chrome. Nothing is scrolled, moved or opened.
@Suite struct ScrollTests {
    private let mapping = Mapping(shotW: 1000, shotH: 1000, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 1000, scale: 1))
    private let down = Command.scroll(x: 150, y: 400, dx: 0, dy: 960)  // 24 lines

    /// A fixed header of 30 links first, then 120 pieces 40 points apart; what is out of view is parked at the page's edge (162 or 982).
    private final class Chrome {
        let page = CGRect(x: 0, y: 155, width: 1512, height: 827)
        let longest = 4060.0
        var offset = 0.0, steps = 0, applied = 0, reads = 0, warps: [CGPoint] = []
        var stuck = false, blind = false, ticker = false, noStep = false, chart = false, few = false
        var delay = 0, sleeps = 0  // the page moves only at the sleep after `delay` of them: Chrome refreshing late

        func reading() -> ScrollReading {
            reads += 1
            if blind { return ScrollReading() }
            if few { return ScrollReading(pieces: [CGRect(x: 0, y: 300, width: 60, height: 20), CGRect(x: 0, y: 400, width: 60, height: 20)]) }
            if chart {  // Bloomberg: a bar of 8 fixed links, and one chart as tall as the page
                return ScrollReading(pieces: (0..<8).map { CGRect(x: 10 * Double($0), y: 170, width: 60, height: 20) }
                    + [CGRect(x: 20, y: 300 - offset, width: 800, height: 2000), CGRect(x: 0, y: page.maxY, width: 60, height: 20)])  // + a parked footer
            }
            var all = (0..<30).map { CGRect(x: 10 * Double($0), y: 170, width: 60, height: 20) }
            all += (0..<120).map { CGRect(x: 20, y: min(page.maxY, max(page.minY + 7, 200 + 40 * Double($0) - offset)), width: 300, height: 20) }
            if ticker { all[40].origin.y -= 30 * Double(reads) }  // one piece moving on its own
            return ScrollReading(pieces: all)
        }

        func move(_ points: Double) { if !stuck { offset = min(longest, max(0, offset + points)) } }

        func absorb(_ log: [(OSEvent, PostTarget)]) {
            for (e, to) in log.dropFirst(applied) where e.kind == .scroll && to == .system { move(-Double(e.dy) * 24.4) }
            applied = log.count
        }
    }

    private func rig(_ c: Chrome, front: pid_t = 42, onTop: Bool = true) -> (Executor, RecordingPoster) {
        let poster = RecordingPoster()
        let e = Executor(mode: .background, targetApp: "FixtureApp", poster: poster)
        e.runningPID = { _ in 42 }
        e.frontmostPID = { front }
        e.pointerLocation = { poster.log.last(where: { $0.1 == .system }).map { ($0.0.x ?? 0, $0.0.y ?? 0) } ?? (50, 50) }  // starts on his tab strip; a system scroll carries it to the page
        e.scroll.sleep = { _ in c.sleeps += 1; if c.sleeps > c.delay { c.absorb(poster.log) } }
        e.scroll.warp = { c.warps.append($0) }
        e.scroll.stack = { _ in [StackedWindow(x: 0, y: 0, w: 2000, h: 2000, isTarget: onTop, owner: onTop ? nil : "Mail")] }
        e.scroll.spot = { _, _ in
            ScrollSpot(frame: c.page, look: { c.reading() }, atEnd: { ScrollSpot.endShows(c.reading().pieces, c.page, down: $0) },
                       step: { down, lines in
                           guard !c.noStep, let i = ScrollSpot.stepTarget(c.reading().pieces, page: c.page, down: down, lines: lines) else { return false }
                           c.steps += 1
                           c.move(i < 30 ? 0 : 200 + 40 * Double(i - 30) - (c.page.maxY - 60) - c.offset)  // the piece comes into view
                           return true
                       })
        }
        return (e, poster)
    }

    private func judged(_ o: ExecOutcome) -> String { o.observed["judged"] ?? "" }

    private func sent(_ poster: RecordingPoster) -> [OSEvent] { poster.log.map(\.0).filter { $0.kind == .scroll } }

    @Test func a_scroll_sent_to_an_app_in_front_goes_to_the_system_at_the_page_and_the_pointer_comes_back() {
        let c = Chrome()
        let (e, poster) = rig(c)
        let out = e.execute(down, mapping: mapping)
        // Five events of 5, 5, 5, 5 and 4 lines to the system stream at the point on the page: no pointer move, nothing to the process.
        #expect(out.ok && out.observed["moved"] == "yes" && out.via == "hid-events" && c.offset > 500)
        #expect(sent(poster).map(\.dy) == [-5, -5, -5, -5, -4] && sent(poster).allSatisfy { $0.x == 150.5 && $0.y == 400.5 })
        #expect(poster.log.allSatisfy { $0.1 == .system && $0.0.kind != .mouseMove } && c.warps == [CGPoint(x: 50, y: 50)])
        // Off the page: its middle. A page that cannot be read: it went out, and says so.
        let b = Chrome()
        b.blind = true
        let (e2, poster2) = rig(b)
        let blind = e2.execute(.scroll(x: 20, y: 20, dx: 0, dy: 960), mapping: mapping)
        #expect(blind.ok && blind.observed["moved"] == "unchecked" && sent(poster2)[0].x == 756 && sent(poster2)[0].y == 568.5)
        // Another app's window on top at the point, or the app behind: no event at all; a piece past the fold is brought into view.
        for (front, onTop) in [(42, false), (7, true)] as [(pid_t, Bool)] {
            let q = Chrome()
            let (e3, poster3) = rig(q, front: front, onTop: onTop)
            let out3 = e3.execute(down, mapping: mapping)
            #expect(out3.ok && out3.via == "ax-scroll" && poster3.log.isEmpty && q.steps == 1 && q.offset > 0 && q.warps.isEmpty)
        }
    }

    @Test func a_stop_ends_the_scroll_watch_and_never_moves_the_pointer_he_has_moved() {
        let c = Chrome()
        c.stuck = true
        let (e, poster) = rig(c)
        e.pointerLocation = { poster.log.isEmpty ? (50, 50) : (900, 900) }  // he took the mouse after the scroll went out
        e.scroll.sleep = { _ in c.sleeps += 1; e.stopOpen() }
        let out = e.execute(down, mapping: mapping)
        #expect(out.error == "stopped" && c.sleeps == 1 && c.steps == 0 && c.warps.isEmpty)
    }

    @Test func a_scroll_that_moves_nothing_is_tried_another_way_then_told() {
        let c = Chrome()
        c.stuck = true
        let (e, poster) = rig(c)
        let out = e.execute(down, mapping: mapping)
        #expect(!out.ok && out.error == "no_effect: the page did not move")
        #expect(sent(poster).count == 5 && c.steps == 1)  // the system way, then the page's own once
        // One piece moving on its own while the page stays put is not the page moving, and parked pieces say nothing.
        let t = Chrome()
        t.stuck = true
        t.ticker = true
        #expect(rig(t).0.execute(down, mapping: mapping).error == "no_effect: the page did not move")
        // Covered and nothing to scroll into view: nothing is sent, and the reason is plain.
        let n = Chrome()
        n.noStep = true
        let (e3, poster3) = rig(n, onTop: false)
        #expect(e3.execute(down, mapping: mapping).error == "no_effect: the app is behind other windows and has no scroll bar to move")
        #expect(poster3.log.isEmpty)
    }

    @Test func a_scroll_at_the_end_of_the_page_is_not_a_failure() {
        let end = Chrome()
        end.offset = end.longest
        let bottom = rig(end).0.execute(down, mapping: mapping)
        #expect(bottom.ok && bottom.observed["reply"] == "Already at the bottom")
        // Mid-page with a scroll that does not land, the last piece is parked at the edge: that is no end.
        let mid = Chrome()
        mid.stuck = true
        #expect(rig(mid).0.execute(down, mapping: mapping).error == "no_effect: the page did not move")
    }
}

extension ScrollTests {
    @Test func a_page_that_moves_late_still_counts_as_moved() {
        let c = Chrome()
        c.delay = 3  // Chrome shows the move only on the 4th look
        let (e, poster) = rig(c)
        let out = e.execute(down, mapping: mapping)
        #expect(out.ok && out.observed["moved"] == "yes" && out.via == "hid-events" && c.steps == 0 && sent(poster).count == 5)
        #expect(judged(out).hasSuffix("moved, 400 ms") && judged(out).hasPrefix("in view 50 before, 50 after"))
        // A chart as tall as the page, shifted, is enough on its own beside 8 fixed links; still, the same page is a failure.
        let t = Chrome()
        t.chart = true
        #expect(rig(t).0.execute(down, mapping: mapping).observed["moved"] == "yes")
        let s = Chrome()
        s.chart = true
        s.stuck = true
        #expect(rig(s).0.execute(down, mapping: mapping).error == "no_effect: the page did not move")
        // Two pieces in view that did not move are too few to say anything: it goes on, unchecked.
        let f = Chrome()
        f.few = true
        #expect(rig(f).0.execute(down, mapping: mapping).observed["moved"] == "unchecked")
    }

    @Test func a_page_that_moved_at_once_is_not_waited_for() {
        let c = Chrome()
        let (e, _) = rig(c)
        let out = e.execute(down, mapping: mapping)
        #expect(out.ok && c.sleeps == 1 && judged(out).hasSuffix("100 ms"))
    }

    @MainActor @Test func a_scroll_is_never_refused_for_a_changed_screen_but_a_click_there_is() async {
        let s = ClientSession(config: SessionConfig())
        let mapping = Mapping(shotW: 1000, shotH: 1000, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 1000, scale: 1))
        s.history.record(seq: 1, ts: 1, changedRect: [0, 0, 10, 10])
        s.history.record(seq: 2, ts: 2, changedRect: [0, 0, 1000, 1000])
        s.latest = mapping
        var done: [String?] = []
        s.events.commandDone = { _, o in done.append(o.error) }
        for line in ["scroll 100 100 0 100", "click 100 100"] {
            s.queue = [WireCommand(cmdID: line, line: line, frameSeq: 1, mode: "dry-run")]
            s.pump()
            for _ in 0..<200 where done.count < (line.hasPrefix("s") ? 1 : 2) { try? await Task.sleep(nanoseconds: 10_000_000) }
        }
        #expect(done.count == 2 && done[0] == nil && done[1] == "stale_target")
    }
}
