import ApplicationServices
import CoreGraphics
import Testing
@testable import FreefallClient

@Suite struct UnderClickTests {
    static func row(_ pid: pid_t, layer: Int = 0, alpha: Double = 1, owner: String = "App",
                    _ r: CGRect = CGRect(x: 0, y: 0, width: 100, height: 100)) -> [String: Any] {
        let bounds: [String: CGFloat] = ["X": r.minX, "Y": r.minY, "Width": r.width, "Height": r.height]
        return [kCGWindowOwnerPID as String: pid, kCGWindowLayer as String: layer, kCGWindowAlpha as String: alpha,
                kCGWindowOwnerName as String: owner, kCGWindowBounds as String: bounds]
    }

    static let point = CGPoint(x: 50, y: 50)

    @Test func theDockOverAWindowIsRefused() {
        let stack = [Self.row(30, layer: 20, owner: "Dock"), Self.row(10)]
        #expect(Apps.ownerAt(Self.point, in: stack) == .blocked("Dock"))
        #expect(Apps.ownerAt(Self.point, in: [Self.row(31, layer: 3, owner: "Other"), Self.row(10)]) == .blocked("Other"))
    }

    @Test func aFloatingPanelOfTheSameAppIsHit() {
        let stack = [Self.row(10, layer: 3), Self.row(10)]
        #expect(Apps.ownerAt(Self.point, in: stack) == .app(10))
    }

    @Test func aNormalWindowStillWorks() {
        let own: pid_t = 99
        let stack = [Self.row(own, layer: 25), Self.row(20, alpha: 0), Self.row(10), Self.row(11)]
        #expect(Apps.ownerAt(Self.point, in: stack, excluding: [own]) == .app(10))
        #expect(Apps.ownerAt(CGPoint(x: 500, y: 500), in: stack) == .none)
    }

    @Test func everyFreshElementGetsTheShortTimeout() {
        var seen: [Float] = []
        _ = AXNode(AXUIElementCreateSystemWide(), setTimeout: { _, s in seen.append(s) })
        #expect(seen == [AXNode.messagingTimeout])
    }
}
