import Foundation

/// A session that closed by itself: only a dead engine is a lost engine.
extension AppState {
    static let linkDropped = "The link to the engine dropped. Freefall is reconnecting."
    static let redialGap: TimeInterval = 30

    /// A live engine gets its real cause, and after a link that was up one reconnect per 30 s with what he typed kept.
    func sessionClosed(_ why: String, now: Date = Date(), redial: () -> Void) {
        let wasUp = status == .connected
        status = .unreachable(why)
        guard engineAlive else {
            engineLost()
            failPending(why)
            return
        }
        let again = wasUp && lastRedial.map { now.timeIntervalSince($0) >= Self.redialGap } ?? wasUp
        overlay.model.dropConfirm()
        talk.drop()
        label = .idle
        endTasks()
        if !again { failPending(why) }
        let said = again ? Self.linkDropped : why
        talkError = said
        overlay.model.showError(said)
        if again {
            lastRedial = now
            redial()
        }
    }
}
