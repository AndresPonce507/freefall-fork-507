import CoreVideo
import Foundation
import FreefallCore
import Testing
@testable import FreefallClient

/// While a password app is in front, no picture and no list of it leaves the Mac. Offline: the Mac is a fake.
@Suite(.serialized) struct PasswordFrontTests {
    typealias App = FrontContext.App
    let base = FrontContextTests()

    @Test func aPasswordAppInFrontSendsNoFrameAndNoListButSettingsStaysSeen() throws {
        let (s, mac) = base.rig()
        s.front.passwordApps = ["1password", "authy", "settings"]  // the engine's list: the system's own names are in it too
        mac.front = App(pid: 300, name: "1Password", bundle: "com.1password.1password")
        s.front.sent(base.frame(1))
        s.setActive(true)
        let named = try #require(mac.sent.first { $0.type == "ax.elements" }?.payload as? AXElements)  // only its name goes out, so the engine knows it is in front
        #expect(named.app == "1Password" && named.elements == [] && named.title == nil && mac.tables.isEmpty && mac.sent.count(where: { $0.type == "ax.elements" }) == 1)
        var pb: CVPixelBuffer?
        CVPixelBufferCreate(nil, 64, 48, kCVPixelFormatType_32BGRA, nil, &pb)
        var sent = 0
        let cap = ScreenCapturer(options: CaptureOptions(), clock: SessionClock()) { _ in sent += 1 }
        cap.withholds = { s.front.passwordAppInFront() }
        let area = FrontContextTests.mapping.display
        cap.emit(try #require(pb), width: 64, height: 48, changed: nil, area: area)
        #expect(sent == 0)
        mac.front = App(pid: 301, name: "System Settings", bundle: "com.apple.systempreferences")
        cap.emit(try #require(pb), width: 64, height: 48, changed: nil, area: area)
        s.front.activated(mac.front)
        #expect(sent == 1 && mac.sent.contains { $0.type == "ax.elements" })
    }
}
