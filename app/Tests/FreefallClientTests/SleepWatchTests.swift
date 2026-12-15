import AppKit
import Testing
@testable import FreefallClient

/// Private notification centers stand in for the system's: no test sleeps or locks the Mac.
struct SleepWatchTests {
    @Test func sleepScreensOffLockAndSwitchingUserEachStopOnce() {
        var t = Date(timeIntervalSince1970: 1_000_000), stops = 0
        let ws = NotificationCenter(), dist = NotificationCenter()
        let w = SleepWatch(workspace: ws, distributed: dist, queue: nil, now: { t }, stop: { stops += 1 })
        let posts: [(NotificationCenter, Notification.Name)] = [(ws, NSWorkspace.willSleepNotification), (ws, NSWorkspace.screensDidSleepNotification),
                                                                (dist, SleepWatch.lockNotice), (ws, NSWorkspace.sessionDidResignActiveNotification)]
        withExtendedLifetime(w) {
            for (i, (center, name)) in posts.enumerated() { center.post(name: name, object: nil); #expect(stops == i + 1); t.addTimeInterval(60) }
            ws.post(name: NSWorkspace.willSleepNotification, object: nil)  // sleep and lock together stop once
            dist.post(name: SleepWatch.lockNotice, object: nil)
            #expect(stops == 5)
        }
    }
}
