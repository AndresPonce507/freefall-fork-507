import Foundation

/// What opening the app does to the popover. It only ever opens it: a popover already showing stays.
enum PopoverOpening {
    enum Action: Equatable { case show, stay, nothing }

    /// `hidden`: opened with `open -j` (the installer) or by itself at login, so he did not ask to see it.
    static func decide(shown: Bool, onboarded: Bool, hidden: Bool) -> Action {
        guard onboarded, !hidden else { return .nothing }
        return shown ? .stay : .show
    }

    /// The menu-bar button counts when its window sits on a screen; in full screen it has none, behind the notch it is pushed off.
    static func buttonUsable(_ frame: CGRect?, screens: [CGRect]) -> Bool {
        guard let frame else { return false }
        return screens.contains { $0.intersects(frame) }
    }

    /// A 1 pt anchor at the top right, under the menu bar, for the popover to hang from when the button is hidden.
    static func fallbackSpot(visible: CGRect) -> CGRect {
        CGRect(x: visible.maxX - 40, y: visible.maxY - 1, width: 1, height: 1)
    }
}
