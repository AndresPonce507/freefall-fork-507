import Combine
import SwiftUI
import Testing
@testable import FreefallClient

@Suite struct QuietOverlayTests {
    @Test func aMicLevelThatSettlesNearItsTargetLandsOnItSoTheTimerRests() {
        let m = BuddyModel()
        var t = 100.0
        m.micLevel = 0.322  // a release step from here is 0.002: inside the window the old snap missed
        m.setMicLevel(0.3)
        for _ in 0..<400 { t += 1.0 / 60; m.advance(pointer: .zero, now: t) }
        #expect(m.micLevel == 0.3 && !m.animating(at: t))
    }

    @MainActor @Test func aMovedMouseRepublishesAndWakesNothingWithoutACompanionOrAPill() {
        let o = OverlayController(); o.model.companion = false
        var publishes = 0
        let bag = o.model.objectWillChange.sink { publishes += 1 }
        defer { bag.cancel(); o.timer?.invalidate() }
        for x in 1...50 { o.model.advance(pointer: CGPoint(x: x * 7, y: 90)); o.pointerMoved() }
        #expect(publishes == 0 && o.timer == nil)
        o.model.companion = true; o.pointerMoved()
        #expect(o.timer != nil)
    }

    @Test func aHoldOrResetOnlyWaitsForItsDeadlineInsteadOfAnimating() {
        let m = BuddyModel(), t0 = BuddyModel.now
        m.set(state: .paused, text: "Stopped")  // clears itself after 4 s
        #expect(!m.animating(at: t0 + 1) && m.nextDeadline.map { abs($0 - (t0 + 4)) < 0.5 } == true)
        m.advance(pointer: .zero, now: t0 + 4.1)
        #expect(m.state == .idle && m.nextDeadline == nil)
    }

    @Test func aGuideLabelIsDarkEnoughToReadOnTheCanopyAndDrawsOnlyOnItsOwnScreen() {
        func luminance(_ c: Color, _ a: NSAppearance.Name) -> Double {
            var l = 0.0
            NSAppearance(named: a)!.performAsCurrentDrawingAppearance {
                let s = NSColor(c).usingColorSpace(.sRGB)!
                let f: (CGFloat) -> Double = { let v = Double($0); return v <= 0.03928 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4) }
                l = 0.2126 * f(s.redComponent) + 0.7152 * f(s.greenComponent) + 0.0722 * f(s.blueComponent)
            }
            return l
        }
        for a in [NSAppearance.Name.aqua, .darkAqua] {
            #expect((luminance(Theme.Palette.canopy, a) + 0.05) / (luminance(InkLayer.labelInk, a) + 0.05) > 6)
        }
        let label = BuddyModel.Ink(shape: "label", rect: CGRect(x: 2000, y: 100, width: 40, height: 20), color: .red, until: 9, text: "Here")
        #expect(!InkLayer.shows(label, origin: .zero, size: CGSize(width: 1440, height: 900)) && InkLayer.shows(label, origin: CGPoint(x: 1440, y: 0), size: CGSize(width: 1440, height: 900)))
    }
}
