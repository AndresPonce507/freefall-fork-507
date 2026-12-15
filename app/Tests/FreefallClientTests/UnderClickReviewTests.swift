import ApplicationServices
import CoreGraphics
import Testing
@testable import FreefallClient
@testable import FreefallCore

@Suite struct UnderClickReviewTests {
    static func row(_ pid: pid_t, layer: Int = 0, _ r: CGRect = CGRect(x: 0, y: 0, width: 100, height: 100)) -> [String: Any] {
        let b: [String: CGFloat] = ["X": r.minX, "Y": r.minY, "Width": r.width, "Height": r.height]
        return [kCGWindowOwnerPID as String: pid, kCGWindowLayer as String: layer, kCGWindowAlpha as String: 1.0,
                kCGWindowOwnerName as String: "App", kCGWindowBounds as String: b]
    }
    static let p = CGPoint(x: 50, y: 50)
    static let elsewhere = CGRect(x: 400, y: 0, width: 100, height: 100)

    // F2: the AX write was delivered but its reply came after the 0.1 s timeout; the text is in the field.
    @Test func aLateAXWriteIsNotTypedASecondTime() {
        var value = ""
        let field = Executor.AXTextField(readValue: { value }, isSettable: { _ in true },
                                         set: { _, _ in value = "hello"; return false })
        let ex = Executor(mode: .background, poster: RecordingPoster())
        ex.axTypeSettleTimeout = 0
        #expect(ex.axType("hello", field: field, planned: [])?.ok == true)  // nil today: key events type it again
    }

    // F3: an app's own panel or alert that is not over its own normal window (Preview's Inspector beside
    // its window, Fonts panel over Safari, an app-modal alert over the desktop) is refused today.
    @Test func anAppsOwnPanelBesideItsWindowIsHit() {
        #expect(Apps.ownerAt(Self.p, in: [Self.row(10, layer: 3), Self.row(20), Self.row(10, Self.elsewhere)]) == .app(10))
        #expect(Apps.ownerAt(Self.p, in: [Self.row(10, layer: 8), Self.row(10, Self.elsewhere)]) == .app(10))
        // Still refused: the Dock, and a panel of an app with no normal window (1Password, Raycast, PiP agent).
        #expect(Apps.ownerAt(Self.p, in: [Self.row(30, layer: 20), Self.row(30, Self.elsewhere), Self.row(10)]) == .blocked("App"))
        #expect(Apps.ownerAt(Self.p, in: [Self.row(31, layer: 3), Self.row(10)]) == .blocked("App"))
    }

    // F1: a covered point is refused and never falls back to the last app; `ownerAt` is the seam.
    @Test func aBlockedPointIsRefusedAndNeverFallsBackToTheLastApp() {
        let ex = Executor(mode: .background, poster: RecordingPoster())
        ex.ownerAt = { _ in .blocked("Dock") }
        let m = Mapping(shotW: 1000, shotH: 1000, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1000, heightPt: 1000, scale: 1))
        let out = ex.execute(.click(x: 10, y: 10, button: .left, count: 1), mapping: m)
        #expect(out.ok == false && out.error?.hasPrefix("off_target_window") == true)
        #expect(ex.postedCount == 0)
    }
}
