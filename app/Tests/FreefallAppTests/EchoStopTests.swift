import Foundation
import Testing
@testable import FreefallApp

/// While Freefall speaks the ear stays on, but only his stop word (one that is not in Freefall's own line) gets through.
@MainActor @Suite struct EchoStopTests {
    private func speaking(_ line: String) -> Rig {
        let r = Rig()
        r.talk.start()
        r.session.speaking = true
        r.session.spokenLine = line
        return r
    }

    @Test func itsOwnVoiceComingBackInIsNeverHeardOrObeyed() async {
        let r = speaking("Found three tabs, and no stop button.")
        r.sound(1)
        for echo in ["found three tabs", "found three tabs and no", "found three tabs and no stop", "stop", "scroll down"] {
            r.ear.onText?(echo, echo == "stop")  // its words, and a command nobody said
        }
        await r.settle()
        #expect(r.ear.fed == [Data([1, 1])] && r.session.heard.isEmpty && r.session.silenced == 1)  // only the press that opened it silenced
    }

    @Test func hisStopWhileItSpeaksIsSentAloneSilencesItAndOnlyOnceReplacesTheEar() async {
        let r = speaking("Found three tabs.")
        r.ear.onText?("found three tabs stop", false)  // the ear's whole text: the echo, then him
        await r.settle()
        r.sound(5)
        await r.settle()
        #expect(r.session.heard == ["u_1 stop true"] && r.session.silenced == 2 && r.made == 2)
    }

    @Test func afterItSpeaksTheEarIsNewSoNothingOfHisIsLostAndItsLateEchoNeverRuns() async {
        let r = speaking("Found three tabs.")
        r.sound(1)
        await r.settle()  // it is heard speaking
        r.holdEar = true  // the new ear is slow to start
        let old = r.ear
        r.session.speaking = false
        r.sound(2)  // he answers at once
        r.sound(3)
        old.onText?("found three tabs should i close them", true)  // the old ear's late echo
        await r.settle()
        r.release()
        r.ear.onText?("scroll down", true)
        await r.settle()
        #expect(old.stopped && r.ear !== old && r.ear.fed == [Data([2, 2]), Data([3, 3])])
        #expect(r.session.heard == ["u_1 scroll down true"])
    }

    @Test func hisUnfinishedSentenceIsSentWhenItsVoiceStartsAndTheEchoJoinedToItIsNot() async {
        let r = Rig()
        r.talk.start()
        r.ear.onText?("and archive it", false)
        await r.settle()
        r.session.speaking = true  // "Sent." starts before he has finished
        r.sound(1)
        r.ear.onText?("and archive it sent", true)
        await r.settle()
        #expect(r.session.heard == ["u_1 and archive it false", "u_1 and archive it true"])
    }
}
