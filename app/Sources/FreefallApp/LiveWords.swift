import AppKit
import Foundation

/// What the capsule and the ear get from his words and his apps.
extension Talk {
    /// The names on screen, then up to 60 app names, none twice.
    static func hints(screen: [String], apps: [String]) -> [String] {
        var seen = Set(screen.map { $0.lowercased() })
        return screen + apps.filter { seen.insert($0.lowercased()).inserted }.prefix(60)
    }

    /// His words as the capsule may show them: runs of four digits or more hidden, the newest 60 characters, nothing in a password app or when the pill is in screen captures.
    static func shown(_ words: String, passwordApp: Bool, capturable: Bool) -> String? {
        guard !passwordApp, !capturable else { return nil }
        let hidden = words.replacingOccurrences(of: #"\d(?:[ ,.-]?\d){3,}"#, with: "••••", options: .regularExpression)
        return hidden.count > 60 ? "…" + hidden.suffix(59) : hidden
    }
}

extension AppState {
    /// Running apps with a Dock icon, then the installed ones.
    static func appNames() -> [String] {
        let running = NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular }.compactMap(\.localizedName)
        return running + installedApps
    }

    private static let installedApps: [String] = ["/Applications", "/System/Applications"].flatMap { dir in
        ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".app") }.map { String($0.dropLast(4)) }
    }
}
