import Foundation
import Testing
@testable import FreefallApp

@Test func opening_the_app_again_shows_the_popover_and_never_hides_it() {
    typealias P = PopoverOpening
    #expect(P.decide(shown: false, onboarded: true, hidden: false) == .show)
    #expect(P.decide(shown: true, onboarded: true, hidden: false) == .stay)  // never a toggle
    #expect(P.decide(shown: false, onboarded: false, hidden: false) == .nothing)  // onboarding is on screen
    #expect(P.decide(shown: false, onboarded: true, hidden: true) == .nothing)  // open -j, or login

    let screen = CGRect(x: 0, y: 0, width: 1440, height: 900)
    #expect(P.buttonUsable(CGRect(x: 1300, y: 880, width: 30, height: 24), screens: [screen]))
    #expect(!P.buttonUsable(CGRect(x: -3000, y: 880, width: 30, height: 24), screens: [screen]))  // pushed off by the notch
    #expect(!P.buttonUsable(nil, screens: [screen]))  // no window: full screen

    let spot = P.fallbackSpot(visible: CGRect(x: 0, y: 0, width: 1440, height: 875))
    #expect(spot.maxY == 875 && spot.maxX < 1440 && spot.maxX > 1300)
}
