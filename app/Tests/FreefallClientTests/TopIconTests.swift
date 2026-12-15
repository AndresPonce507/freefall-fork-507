import CoreGraphics
import Testing
@testable import FreefallClient

/// The icon at the top centre of the screen. Pure model checks: no window, no real pointer.
@Suite struct TopIconTests {
    private let plain = TopScreen(id: 1, frame: CGRect(x: 0, y: 0, width: 1440, height: 900), menuBar: 24, notch: 0)
    private let notched = TopScreen(id: 2, frame: CGRect(x: 1440, y: 0, width: 1512, height: 982), menuBar: 24, notch: 38)
    private let fullScreen = TopScreen(id: 3, frame: CGRect(x: 3000, y: 0, width: 1920, height: 1080), menuBar: 0, notch: 0)

    @Test func onShowsItOnTheScreenWithThePointerAndOffAndIdleShowsNothing() {
        let m = BuddyModel()
        m.placeTop(pointer: CGPoint(x: 100, y: 100), screens: [plain, notched])
        #expect(m.topSpot == nil)
        m.set(state: .listening)
        m.placeTop(pointer: CGPoint(x: 1500, y: 300), screens: [plain, notched])
        #expect(m.topSpot?.display == 2)
        m.set(state: .idle)
        m.placeTop(pointer: CGPoint(x: 1500, y: 300), screens: [plain, notched])
        #expect(m.topSpot == nil)
    }

    @Test func itSitsBelowTheMenuBarAndTheNotchAndStaysWhenThePointerMoves() {
        for (screen, inset) in [(plain, 24.0), (notched, 38.0), (fullScreen, 0.0)] {
            let m = BuddyModel()
            m.set(state: .working)
            m.placeTop(pointer: CGPoint(x: screen.frame.midX, y: 200), screens: [plain, notched, fullScreen])
            #expect(m.topSpot == TopSpot(display: screen.id, y: inset + TopSpot.gap))
            m.placeTop(pointer: CGPoint(x: 10, y: 10), screens: [plain, notched, fullScreen])  // pointer moved to another screen
            #expect(m.topSpot?.display == screen.id)
        }
    }

    @Test func aQuestionKeepsItsButtonsAndTakesClicksAndWinsOverASentence() {
        let m = BuddyModel()
        m.say("Found it")
        #expect(m.topContent == .line("Found it") && !m.hasButtons)  // clicks go through a sentence
        m.requestConfirm(id: "c1", summary: "Press Send", countdown: 10)
        #expect(m.topContent == .question && m.hasButtons)
        m.answerConfirm(false)
        m.set(state: .working)
        #expect(m.hasButtons)  // the stop button
    }

    @Test func wordsHeSaidAndWordsFreefallSaysShowForAMomentAndThenGo() {
        for speak in [{ (m: BuddyModel) in m.transcript("search for Jev") }, { m in m.say("Found Jev") }] {
            let m = BuddyModel()
            speak(m)
            let t0 = BuddyModel.now
            m.advance(pointer: .zero, now: t0 + 1)
            #expect(m.bubble != nil && m.shows)
            m.advance(pointer: .zero, now: t0 + 8)
            #expect(m.bubble == nil && !m.shows)
        }
    }
}
