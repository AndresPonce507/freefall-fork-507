import Foundation
import Testing
@testable import FreefallApp

@MainActor @Test func aDroppedLinkToALiveEngineSaysSoAndIsNotAnEngineLoss() {
    let app = AppState()
    app.status = .connected
    var redials = 0
    app.sessionClosed("closed (1006)") { redials += 1 }
    #expect(app.talkError == AppState.linkDropped && redials == 1)
    #expect(app.status == .unreachable("closed (1006)"))
}

@MainActor @Test func theLinkIsRedialedOncePer30SecondsAndOnlyAfterItWasUp() {
    let app = AppState()
    let t0 = Date(timeIntervalSince1970: 1_000)
    var redials = 0
    func drop(after s: TimeInterval, up: Bool = true) {
        app.status = up ? .connected : .connecting
        app.sessionClosed("closed (1006)", now: t0.addingTimeInterval(s)) { redials += 1 }
    }
    drop(after: 0); drop(after: 10)
    #expect(redials == 1 && app.talkError == "closed (1006)", "a second drop inside 30 s must show the cause, not redial")
    drop(after: 31)
    #expect(redials == 2)
    drop(after: 100, up: false)
    #expect(redials == 2, "a session that never came up says why and is not redialed")
}
