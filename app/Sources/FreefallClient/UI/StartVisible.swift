import AppKit

/// The two things Freefall asks of the app about being hidden.
@MainActor public protocol Unhiding: AnyObject {
    var isHidden: Bool { get }
    func unhideWithoutActivation()
}

extension NSApplication: Unhiding {}

public enum StartVisible {
    private static var busy = false

    /// `open -j` and Hide Others start or leave us hidden, and nothing we order front shows then. Unhides without
    /// activating (the app in front keeps the keyboard); true when it was hidden. A hide that lands meanwhile cannot loop.
    @MainActor @discardableResult public static func run(_ app: Unhiding) -> Bool {
        guard !busy, app.isHidden else { return false }
        busy = true
        defer { busy = false }
        app.unhideWithoutActivation()
        return true
    }
}
