import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

@MainActor @Suite(.serialized) struct SightRepairTests {
    final class FakeApp: Unhiding {
        var isHidden: Bool
        var unhid = 0, onUnhide: (() -> Void)?
        init(hidden: Bool) { isHidden = hidden }
        func unhideWithoutActivation() { unhid += 1; isHidden = false; onUnhide?() }
    }

    /// A rig whose panel is not on the screen until `reshow(1)`; `fixes` is the step that finally shows it.
    func rig(awake: Bool = true, fixes: Int? = 1) -> (CountdownTests.Rig, steps: () -> [Int]) {
        let r = CountdownTests.Rig(sees: false)
        var steps: [Int] = []
        r.m.screenAwake = { _ in awake }
        r.m.reshow = { n in steps.append(n); if n == fixes { r.m.screenReady = { _ in true } } }
        return (r, { steps })
    }

    @Test func aHiddenStartIsShownWithoutTakingFocus() {
        let hidden = FakeApp(hidden: true), shown = FakeApp(hidden: false)
        #expect(StartVisible.run(hidden) && hidden.unhid == 1 && !hidden.isHidden)  // the protocol has no activate: the app in front keeps the keys
        #expect(!StartVisible.run(shown) && shown.unhid == 0)
        let hideOthers = FakeApp(hidden: true)  // a hide that lands while we unhide must not start it again
        hideOthers.onUnhide = { hideOthers.isHidden = true; _ = StartVisible.run(hideOthers) }
        _ = StartVisible.run(hideOthers)
        #expect(hideOthers.unhid == 1)
    }

    @Test func aCountdownWhoseWindowIsHiddenRepairsItAndThenRuns() {
        let (r, steps) = rig()
        r.ask("a")
        r.run(4.1)  // repaired at 0.2 s: the four seconds count from there
        #expect(r.replies.isEmpty && steps() == [1])
        r.run(0.4)
        #expect(r.replies == ["a true"])
        let (q, qsteps) = rig()
        q.ask("w", auto: false, countdown: 60)  // a question is repaired the same way
        q.run(0.3)
        #expect(qsteps() == [1])
        let (again, asteps) = rig(fixes: 2)  // rebuilt: the old frame does not count as laid out until the new panel reports its own
        again.ask("c")
        again.run(2)
        #expect(asteps() == [1, 2] && again.m.confirm?.seen == 0 && again.m.confirm?.laidOut == false && again.m.pillRect == nil)
        again.m.pillRect = CGRect(x: 600, y: 6, width: 220, height: 34)
        again.run(3.9)
        #expect(again.replies.isEmpty)
        again.run(0.3)
        #expect(again.replies == ["c true"])
        let (esc, esteps) = rig(fixes: nil)
        esc.ask("b")
        esc.run(0.5)
        esc.m.declineAll()  // Esc during the repair ends it
        esc.run(2)
        #expect(esteps() == [1] && esc.replies == ["b false"])
    }

    @Test func aCountdownThatCanNeverBeSeenIsANoAndIsListed() throws {
        let (r, steps) = rig(fixes: nil)
        var got: [String] = []
        r.m.onConfirm = { id, ok in got.append("\(id) \(ok) \(r.m.answerReason ?? "-")") }
        r.ask("a")
        r.run(3.5)
        #expect(steps() == [1, 2] && got == ["a false not_shown"])  // the engine is told why, so it lists it
        let (locked, lsteps) = rig(awake: false, fixes: nil)  // a locked or sleeping screen is his, not a problem
        locked.m.onConfirm = { id, ok in got.append("\(id) \(ok) \(locked.m.answerReason ?? "-")") }
        locked.ask("b")
        locked.run(3.5)
        #expect(lsteps().isEmpty && got.last == "b false -")
        let wire = String(decoding: try JSONEncoder().encode(ConfirmReply(confirmID: "a", approved: false, reason: "not_shown")), as: UTF8.self)
        #expect(wire.contains("\"reason\":\"not_shown\""))
    }
}
