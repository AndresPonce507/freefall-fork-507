import AppKit
import CoreGraphics
import FreefallCore
import ScreenCaptureKit

/// When to start capture again; pure, so nothing here touches ScreenCaptureKit.
/// Errors back off (0.5 s doubling to 30 s) until a frame goes out, so a start that keeps failing never spins.
struct CaptureKeeper {
    enum Why { case error, wake, display }
    private var failures = 0

    /// Seconds to wait before starting again.
    mutating func restart(_ why: Why) -> Double {
        guard why == .error else { return why == .display ? 0 : 1 }
        defer { failures += 1 }
        return min(0.5 * Double(1 << min(failures, 6)), 30)
    }

    mutating func delivered() { failures = 0 }
}

/// Which display capture should be on, judged from the pointer. A move to another display needs a
/// second look (`settled` skips that); a resized or unplugged display is acted on at once.
struct DisplayWatch {
    private var pending: UInt32?

    mutating func next(pointer: CGPoint, displays: [DisplayGeometry], current: DisplayGeometry, settled: Bool = false) -> DisplayGeometry? {
        let here = displays.first { $0.id == current.id }
        guard let wanted = displays.first(where: { $0.contains(pointer.x, pointer.y) }) ?? here ?? displays.first else { return nil }
        if wanted.id == current.id {
            pending = nil
            return wanted == current ? nil : wanted
        }
        if here != nil, !settled, pending != wanted.id {
            pending = wanted.id
            return nil
        }
        pending = nil
        return wanted
    }
}

extension ScreenCapturer {
    /// Capture queue: drop the stream and start it again after the keeper's delay, unless stop() was called.
    func restart(_ why: CaptureKeeper.Why) {
        guard !stopped, !starting else { return }
        let delay = keeper.restart(why)
        restartItem?.cancel()
        let old = stream
        stream = nil
        held = nil
        regionPending = false
        gate.reset()
        schedule(nil)
        Task { try? await old?.stopCapture() }
        onLog?("capture restarting in \(delay) s")
        let item = DispatchWorkItem { [weak self] in self?.startAgain() }
        restartItem = item
        queue.asyncAfter(deadline: .now() + delay, execute: item)
    }

    private func startAgain() {
        guard !stopped else { return }
        starting = true  // a wake or display change meanwhile must not start a second stream
        Task {
            var failed = false
            do { try await start() } catch {
                onLog?("capture restart failed: \(error.localizedDescription)")
                failed = true
            }
            queue.async {
                self.starting = false
                if failed { self.restart(.error) }
            }
        }
    }

    /// Capture queue, screen mode: follow the display the pointer is on (at most once a second unless `settled`).
    func followDisplay(settled: Bool = false) {
        guard options.mode == .screen, stream != nil, settled || clock.now() - lastDisplayCheck >= 1 else { return }
        lastDisplayCheck = clock.now()
        guard let next = watch.next(pointer: Displays.pointer, displays: Displays.all(), current: fullDisplay, settled: settled) else { return }
        options.displayID = next.id
        restart(.display)
    }

    /// Wake and screen changes, for as long as the capturer lives.
    func watchSystem() {
        guard observers.isEmpty else { return }
        let wake = NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: nil) { [weak self] _ in
            self?.queue.async { self?.restart(.wake) }
        }
        let screens = NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: nil) { [weak self] _ in
            self?.queue.async { self?.followDisplay(settled: true) }
        }
        observers = [wake, screens]
    }

    func unwatchSystem() {
        observers.forEach { NSWorkspace.shared.notificationCenter.removeObserver($0); NotificationCenter.default.removeObserver($0) }
        observers = []
    }
}
