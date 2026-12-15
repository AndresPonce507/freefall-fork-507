import Foundation
import FreefallCore

extension Executor {
    /// Ends an `open` that is waiting, at once. Called by the session's halt before it queues the release.
    public func stopOpen() { openStop.request() }

    /// Waits for the launch callback in short slices so Stop can end it; nil when it signalled.
    func awaitLaunch(_ done: DispatchSemaphore, slice: Double = 0.05, limit: Double = 5) -> String? {
        let end = DispatchTime.now() + limit
        while done.wait(timeout: .now() + slice) == .timedOut {
            if openStop.isStopped { return "stopped" }
            if DispatchTime.now() >= end { return "open_timeout" }
        }
        return nil
    }

    /// Waits up to 3 s for the opened app to run with a window; false when Stop ended the wait.
    func awaitWindow(_ target: OpenTarget) -> Bool {
        var looks = 0
        while looks < 30, !openStop.isStopped, !(openedPID(target).map(hasWindow) ?? false) {
            openSleep(0.1)
            looks += 1
        }
        return !openStop.isStopped
    }
}

/// Whether Stop was pressed since the last `arm`. The session arms on main right before it hands an `open` over, so a Stop
/// that came earlier never ends it; `epoch` tells an older open that a newer one was armed after it was stopped.
final class OpenStop {
    private let lock = NSLock()
    private var stopped = false
    private var armedCount = 0

    func arm() { lock.withLock { stopped = false; armedCount += 1 } }
    func request() { lock.withLock { stopped = true } }
    var isStopped: Bool { lock.withLock { stopped } }
    var epoch: Int { lock.withLock { armedCount } }
}
