import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Keys, clicks and typing reach the right app and field. Offline: fake app,
/// frame and focus state; nothing is posted, focused or opened.
@Suite struct RightAppTests {
    @Test func keysGoToTheAppInFrontOrTheOneJustOpened() {
        let e = Executor(mode: .background, poster: RecordingPoster())
        var front: pid_t? = 10
        e.frontmostPID = { front }
        e.lastPID = 5  // an app he clicked earlier
        #expect(e.targetPID(at: nil) == 10)
        e.opened = OpenedApp(pid: 20, frontAtOpen: 10)
        #expect(e.targetPID(at: nil) == 20)
        front = 30  // he went somewhere else
        #expect(e.targetPID(at: nil) == 30)
        front = 10  // and came back: the opened app is forgotten
        #expect(e.targetPID(at: nil) == 10)
        // A system layer on top of the point: no app is guessed, the click and the inspect are refused.
        e.ownerAt = { _ in .blocked("Dock") }
        let m = Mapping(shotW: 100, shotH: 100, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 100, heightPt: 100, scale: 1))
        let blocked = e.execute(.inspect(x: 0, y: 0, w: 20, h: 20), mapping: m)
        #expect(e.targetPID(at: CGPoint(x: 10, y: 10)) == nil)
        #expect(blocked.error == "off_target_window: blocked by another app's window" && blocked.localNote == "Blocked by Dock")
        e.ownerAt = { _ in .none }
        // Attack: in Drive, keys never reach Freefall's own window.
        let poster = RecordingPoster()
        let d = Executor(mode: .drive, poster: poster)
        d.frontmostPID = { d.ownPID }
        let out = d.execute(.type(text: "hi"), mapping: nil)
        #expect(!out.ok && out.error?.hasPrefix("freefall_in_front") == true && poster.log.isEmpty)
    }

    @Test func aClickIsRefusedWhenTheScreenChangedAroundItWhateverTheAge() {
        var h = FrameHistory()
        h.record(seq: 1, ts: 10.0, changedRect: nil)
        h.record(seq: 2, ts: 10.1, changedRect: [100, 100, 40, 40])
        #expect(h.isStale(seq: 1, now: 10.2, point: (120, 120)))
        #expect(!h.isStale(seq: 1, now: 10.2, point: (900, 700)))
        #expect(!h.isStale(seq: 1, now: 10.2))  // no target: only the age gate applies
    }

    @Test func focusingATextFieldParksTheCaretAtTheEnd() {
        var log: [String] = []
        func field(focus: Bool) -> Executor.FocusTarget {
            Executor.FocusTarget(setFocused: { log.append("focus"); return focus }, valueLength: { 2 },
                                 setSelection: { log.append("range \($0.location),\($0.length)"); return true })
        }
        #expect(Executor.focusAtEnd(field(focus: true)))
        #expect(log == ["focus", "range 2,0"])
        log = []
        #expect(!Executor.focusAtEnd(field(focus: false)))
        #expect(log == ["focus"])
    }

    @Test func typingUsesARememberedFieldOnlyWhileItStillHasTheFocus() {
        func pick(_ focused: Int?, _ remembered: Int?, has: Bool) -> Int? {
            Executor.typingField(focused: focused, remembered: remembered, isText: { $0 > 0 }, hasFocus: { _ in has })
        }
        #expect(pick(1, 2, has: true) == 1)  // the field in focus wins
        #expect(pick(nil, 2, has: true) == 2)
        #expect(pick(nil, 2, has: false) == nil)  // he left it
        #expect(pick(0, 2, has: false) == nil)
    }

    @Test func openAnswersOkOnlyOnceTheAppHasAWindowOrAfterThreeSeconds() {
        func opener(window: @escaping (Int) -> Bool) -> (Executor, () -> Int) {
            let e = Executor(mode: .background, poster: RecordingPoster())
            var sleeps = 0, polls = 0
            e.resolveOpen = { _ in .app(path: "/Applications/Notes.app") }
            e.performOpen = { _, _ in nil }
            e.frontmostPID = { 10 }
            e.openedPID = { _ in 77 }
            e.hasWindow = { _ in polls += 1; return window(polls) }
            e.openSleep = { _ in sleeps += 1 }
            return (e, { sleeps })
        }
        let (a, aSleeps) = opener { $0 >= 4 }  // the window shows up on the fourth look
        let out = a.execute(.open(target: "Notes"), mapping: nil)
        #expect(out.ok && aSleeps() == 3)
        #expect(a.opened == OpenedApp(pid: 77, frontAtOpen: 10) && a.targetPID(at: nil) == 77)
        let (b, bSleeps) = opener { _ in false }  // never shows one: answer after 3 s (30 looks of 0.1 s)
        #expect(b.execute(.open(target: "Notes"), mapping: nil).ok && bSleeps() == 30)
    }
}
