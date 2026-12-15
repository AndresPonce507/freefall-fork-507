import Foundation

/// What to do when the engine we started stops by itself: start it once more, but not again when it dies
/// within 30 seconds of the last time, or for the third time within 10 minutes. A brain he runs himself, or one the app stopped on purpose, never
/// reaches this (BrainProcess reports only its own unexpected endings). Everything runs on the main queue.
public final class EngineCare {
    public static let window: TimeInterval = 30
    static let longWindow: TimeInterval = 600
    public static let restartedNotice = "Freefall's engine stopped and is running again."
    public static let keepsStopping = "Freefall's engine keeps stopping."

    public enum Event: Equatable {
        case restart  // start the engine and reconnect now; the running task is over
        case running(String)  // the restart worked: say this once
        case gaveUp(String)  // no third start: say this, and drop what was waiting
    }

    public var onEvent: ((Event) -> Void)?
    private let now: () -> Date
    private var deaths: [Date] = []
    private var announce = false

    public init(brain: BrainProcess, now: @escaping () -> Date = Date.init) {
        self.now = now
        brain.onExit = { [weak self] in self?.died($0) }
    }

    func died(_ exit: BrainProcess.Exit) {
        let t = now()
        let quick = deaths.last.map { t.timeIntervalSince($0) <= Self.window } ?? false
        deaths = deaths.filter { t.timeIntervalSince($0) <= Self.longWindow } + [t]
        if quick || deaths.count >= 3 {
            announce = false
            let line = exit.lastLine.isEmpty ? "" : " Its last line: \(exit.lastLine)"
            onEvent?(.gaveUp(Self.keepsStopping + line))
        } else {
            announce = true
            onEvent?(.restart)
        }
    }

    /// The restart did not work: its "running again" must not show at some later connect.
    public func restartFailed() { announce = false }

    /// The restarted engine proved itself and the session is connected again.
    public func engineIsUp() {
        guard announce else { return }
        announce = false
        onEvent?(.running(Self.restartedNotice))
    }
}
