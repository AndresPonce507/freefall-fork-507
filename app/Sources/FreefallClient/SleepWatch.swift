import AppKit

/// Everything stops when the Mac goes to sleep, the screens go off, the screen locks or another user
/// takes over, like Esc twice. Nothing resumes by itself on waking. Notices that arrive together
/// (sleep and lock) stop once.
public final class SleepWatch {
    public static let lockNotice = Notification.Name("com.apple.screenIsLocked")
    static let together: TimeInterval = 2

    private var tokens: [(NotificationCenter, NSObjectProtocol)] = []
    private let stop: () -> Void
    private let now: () -> Date
    private var lastStop: Date?

    /// `queue` is where `stop` runs; the centers and the clock are injected for tests.
    public init(workspace: NotificationCenter = NSWorkspace.shared.notificationCenter,
                distributed: NotificationCenter = DistributedNotificationCenter.default(),
                queue: OperationQueue? = .main, now: @escaping () -> Date = Date.init,
                stop: @escaping () -> Void)
    {
        self.stop = stop
        self.now = now
        let names: [(NotificationCenter, Notification.Name)] = [
            (workspace, NSWorkspace.willSleepNotification), (workspace, NSWorkspace.screensDidSleepNotification),
            (workspace, NSWorkspace.sessionDidResignActiveNotification), (distributed, Self.lockNotice),
        ]
        tokens = names.map { center, name in
            (center, center.addObserver(forName: name, object: nil, queue: queue) { [weak self] _ in self?.fire() })
        }
    }

    deinit { tokens.forEach { $0.0.removeObserver($0.1) } }

    private func fire() {
        let t = now()
        if let last = lastStop, t.timeIntervalSince(last) < Self.together { return }
        lastStop = t
        stop()
    }
}
