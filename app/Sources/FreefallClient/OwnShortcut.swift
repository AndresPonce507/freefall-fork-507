import Foundation
import FreefallCore

/// ⌘R is also Freefall's own on/off key, and the Carbon hot key cannot tell a key Freefall posted from his.
/// So the key is never switched off: a ⌘R that Freefall posts to the whole Mac only marks a short moment
/// in which the hot key ignores a press. The moment ends by itself, and a press of his in it is lost.
public enum OwnShortcut {
    public static let quietSeconds: TimeInterval = 0.5
    private static let lock = NSLock()
    nonisolated(unsafe) private static var postedAt = -TimeInterval.infinity

    static func noted(_ e: OSEvent) {
        guard e.kind == .keyDown, e.key == "r", e.flags & Keys.flags(for: ["cmd"]) != 0 else { return }
        lock.withLock { postedAt = ProcessInfo.processInfo.systemUptime }
    }

    /// ⌘R is also Freefall's talk key: at the HID stream its hot key takes the press, so a ⌘R the plan posts goes to the app in front by pid.
    static func route(_ e: OSEvent, _ target: PostTarget, front: () -> pid_t?) -> PostTarget {
        guard target == .system, e.key == "r", e.flags & Keys.flags(for: ["cmd"]) != 0, let front = front() else { return target }
        return .process(front)
    }

    /// True while a ⌘R that Freefall posted is still on its way to the hot key.
    public static func isOwn() -> Bool {
        lock.withLock { ProcessInfo.processInfo.systemUptime - postedAt < quietSeconds }
    }

    static func reset() { lock.withLock { postedAt = -TimeInterval.infinity } }
}
