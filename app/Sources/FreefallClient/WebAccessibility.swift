import AppKit

public enum AppKind: Equatable { case native, electron, chromium }

/// Electron apps and Chromium browsers build their accessibility tree only
/// when asked; each kind is asked in its own way.
public enum WebAccessibility {
    static let chromiumBrowsers: Set<String> = [
        "com.google.Chrome", "com.google.Chrome.beta", "com.google.Chrome.dev", "com.google.Chrome.canary", "org.chromium.Chromium",
        "com.microsoft.edgemac", "com.brave.Browser", "company.thebrowser.Browser", "com.vivaldi.Vivaldi", "com.operasoftware.Opera",
    ]

    /// `frameworks`: the file names inside the app's `Contents/Frameworks`.
    public static func kind(bundleID: String?, frameworks: [String]) -> AppKind {
        if frameworks.contains("Electron Framework.framework") { return .electron }
        return bundleID.map(chromiumBrowsers.contains) == true ? .chromium : .native
    }

    public static func attribute(for kind: AppKind) -> String? {
        switch kind {
        case .electron: return "AXManualAccessibility"
        case .chromium: return "AXEnhancedUserInterface"  // upsets window managers: always put back
        case .native: return nil
        }
    }

    /// A list with nothing in it, or only the menu bar's: the page is not being read.
    static func listsNothing(_ roles: [String]) -> Bool {
        roles.allSatisfy { ["AXMenuItem", "AXMenuBarItem", "AXMenuButton"].contains($0) }
    }
}

/// An app's accessibility flag, read and written; tests swap it for a fake.
struct AXFlags {
    var read: (pid_t, String) -> Bool?
    var write: (pid_t, String, Bool) -> Bool

    static let live = AXFlags(read: { AXNode.application(pid: $0).attr($1) as? Bool },
                              write: { AXNode.application(pid: $0).set($1, $2 ? kCFBooleanTrue : kCFBooleanFalse) })
}

/// Switches web accessibility on for the front app only, and back off when
/// the front app changes or Freefall stops. A flag the app already had on is
/// never touched, so it is never switched off either.
public final class WebAXSwitch: @unchecked Sendable {
    public static let shared = WebAXSwitch()
    private let lock = NSLock()
    private var on: (pid: pid_t, attribute: String)?
    private var kinds: [String: AppKind] = [:]
    /// The app that has had its switch pressed again since it came to the front.
    private var nudged: pid_t?
    private let flags: AXFlags

    private convenience init() { self.init(flags: .live) }

    init(flags: AXFlags) {
        self.flags = flags
        NotificationCenter.default.addObserver(forName: NSApplication.willTerminateNotification, object: nil, queue: nil) { [weak self] _ in
            self?.restore()
        }
    }

    public func activate(_ app: NSRunningApplication) {
        lock.lock()
        defer { lock.unlock() }
        if nudged != app.processIdentifier { nudged = nil }
        if let current = on, current.pid != app.processIdentifier || !app.isActive { restoreLocked() }
        guard on == nil, app.isActive, let attribute = WebAccessibility.attribute(for: kind(of: app)) else { return }
        let pid = app.processIdentifier
        guard flags.read(pid, attribute) != true, flags.write(pid, attribute, true) else { return }
        on = (pid, attribute)
    }

    /// A browser or Electron app that lists nothing gets its flag pressed again, once each time it comes to the front.
    /// False when it was not pressed. The flag ends on, as it was; what Freefall switched on is still put back by `restore`.
    @discardableResult
    public func nudge(_ app: NSRunningApplication) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return nudgeLocked(pid: app.processIdentifier, kind: kind(of: app))
    }

    func nudgeLocked(pid: pid_t, kind: AppKind) -> Bool {
        guard nudged != pid, let attribute = WebAccessibility.attribute(for: kind),
              flags.read(pid, attribute) == true else { return false }
        nudged = pid
        _ = flags.write(pid, attribute, false)
        return flags.write(pid, attribute, true)
    }

    public func restore() {
        lock.lock()
        defer { lock.unlock() }
        nudged = nil
        restoreLocked()
    }

    private func restoreLocked() {
        guard let current = on else { return }
        _ = flags.write(current.pid, current.attribute, false)
        on = nil
    }

    private func kind(of app: NSRunningApplication) -> AppKind {
        let id = app.bundleIdentifier ?? ""
        if let k = kinds[id] { return k }
        let dir = app.bundleURL?.appendingPathComponent("Contents/Frameworks")
        let names = dir.flatMap { try? FileManager.default.contentsOfDirectory(atPath: $0.path) } ?? []
        let k = WebAccessibility.kind(bundleID: app.bundleIdentifier, frameworks: names)
        kinds[id] = k
        return k
    }
}
