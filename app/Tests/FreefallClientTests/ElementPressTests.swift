import CoreGraphics
import Testing
@testable import FreefallClient
@testable import FreefallCore

struct ElementPressTests {
    private let listed = ElementSnapshot(role: "AXButton", name: "Send", frame: [10, 20, 60, 24], enabled: true, pid: 1)

    @Test func aUniquelyNamedButtonThatOnlyMovedIsPressedButAResizedOrRepeatedOneIsNot() {
        let moved = ElementSnapshot(role: "AXButton", name: "Send", frame: [10, 90, 60, 24], enabled: true, pid: 1)
        let resized = ElementSnapshot(role: "AXButton", name: "Send", frame: [10, 20, 90, 24], enabled: true, pid: 1)
        let e = Executor(mode: .dryRun)
        e.frontmostPID = { 1 }
        func press(_ now: ElementSnapshot, mayMove: Bool = true) -> ExecOutcome {
            e.executeElement(.pressElement(n: 1), node: .application(pid: 1), expected: listed, mapping: nil, front: 1, mayMove: mayMove,
                             read: { _ in now })
        }
        #expect(press(moved).ok)
        #expect(press(resized).error == "stale_target")
        #expect(press(moved, mayMove: false).error == "stale_target")  // a Delete on every row: the cell may now show another item
    }

    @Test func aClickAtAnElementCoveredByAnotherPartOrAnotherAppRefuses() {
        let poster = RecordingPoster()
        let e = Executor(mode: .drive, poster: poster)
        e.frontmostPID = { 1 }
        let own = CGRect(x: 10, y: 20, width: 60, height: 24)
        func press(owner: PointOwner, top: CGRect) -> ExecOutcome {
            e.ownerAt = { _ in owner }
            return e.executeElement(.pressElement(n: 1), node: .application(pid: 1), expected: listed, mapping: nil, front: 1,
                                    read: { _ in self.listed }, topFrame: { _ in top })
        }
        #expect(press(owner: .app(1), top: CGRect(x: 0, y: 0, width: 1440, height: 40)).error == "stale_target")  // a banner of its own app
        #expect(press(owner: .blocked("Notification Center"), top: own).error == "stale_target")  // another app's banner or window
        #expect(press(owner: .app(2), top: own).error == "stale_target" && poster.log.isEmpty)
    }
}
