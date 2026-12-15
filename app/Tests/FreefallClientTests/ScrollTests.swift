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
        var stuck = false, blind = false, ticker = false, noStep = false

        func reading() -> ScrollReading {
            reads += 1
            if blind { return ScrollReading() }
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
        e.pointerLocation = { (50, 50) }  // on his tab strip, off the page
        e.scroll.settle = 0
        e.scroll.sleep = { _ in c.absorb(poster.log) }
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
