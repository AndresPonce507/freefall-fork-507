import Foundation

/// What the talk key (⌘R) does. Pure: the caller passes what it sees and carries out the answer.
///
/// Press while off: start listening. Let go after a short tap: it stays on.
/// Let go after a hold of 0.4 s or more: it stops (push to talk).
/// Press while on: the words not settled yet are finished and sent, then it closes. A running task goes on.
/// Press while a task runs and the mic is off: stop everything, unless a question is up (then it only turns the mic on).
struct TalkKey {
    enum Action: Equatable { case startListening, stopListening, stopEverything, nothing }

    static let holdSeconds: TimeInterval = 0.4

    /// When the current press started listening. Nil when the press did something else.
    private var pressedAt: TimeInterval?

    /// A task of this live session is running and can be stopped. A record left "active" by an older
    /// session is history, and after a stop the press must listen, not stop again.
    static func working(tasks: [TaskRecord], session: String?, connected: Bool, stopped: Bool = false) -> Bool {
        connected && !stopped && TaskBook.activeIndex(session: session, in: tasks) != nil
    }

    mutating func down(at now: TimeInterval, listening: Bool, working: Bool, asking: Bool = false) -> Action {
        pressedAt = nil
        if listening { return .stopListening }
        if working && !asking { return .stopEverything }  // a question is answered by him, never by the talk key
        pressedAt = now
        return .startListening
    }

    mutating func up(at now: TimeInterval) -> Action {
        defer { pressedAt = nil }
        guard let pressedAt else { return .nothing }
        return now - pressedAt >= Self.holdSeconds ? .stopListening : .nothing
    }
}
