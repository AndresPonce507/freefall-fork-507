import AVFoundation
import FreefallClient
import Foundation
import Testing
@testable import FreefallApp

final class FakeEar: Ear {
    var onText: ((String, Bool) -> Void)?
    var onError: ((Error) -> Void)?
    var fed: [Data] = []
    var stopped = false
    /// What `finish()` delivers as the final text.
    var onFinish = ""
    var finishes = 0
    func start(hints: [String]) async throws {}
    func feed(_ pcm: Data) { fed.append(pcm) }
    func finish() async {
        finishes += 1
        if !onFinish.isEmpty { onText?(onFinish, true) }
    }
    func stop() { stopped = true }
}

final class FakeMic: Microphone {
    var onChunk: ((Data) -> Void)?
    var onLevel: ((Double) -> Void)?
    var onFailure: ((Error) -> Void)?
    var permission = AVAuthorizationStatus.authorized
    var running = false
    /// The last piece of sound, which a real microphone hands over when it stops.
    var tail: Data?
    func prepare() {}
    func start() throws { running = true }
    func stop() {
        guard running else { return }
        running = false
        if let tail { onChunk?(tail) }
    }
}

final class FakeSession: TalkSession {
    var speaking = false
    var spokenLine = ""
    var silenced = 0
    var namesOnScreen = ["Reply", "Send"]
    var active: [Bool] = []
    var heard: [String] = []
    func setActive(_ on: Bool) { active.append(on) }
    func resumeInput() {}
    func stopSpeaking() {
        silenced += 1
        speaking = false
    }
    func hear(utterance: String, text: String, final: Bool) { heard.append("\(utterance) \(text) \(final)") }
}

@MainActor final class Rig {
    let mic = FakeMic()
    var ear = FakeEar()
    var made = 0
    let session = FakeSession()
    var hasEar = true
    /// Held back: the recogniser is not ready until `release()`.
    var waiting: ((Ear?) -> Void)?
    var holdEar = false
    var timers: [(live: Bool, seconds: TimeInterval, work: () -> Void)] = []
    var talk: Talk!

    init() {
        talk = Talk(
            mic: mic,
            makeEar: { [unowned self] _, onText, onError, done in
                if made > 0 { self.ear = FakeEar() }  // a replacement is a new ear
                made += 1
                self.ear.onText = onText  // set before the ear starts, as the real one demands
                self.ear.onError = onError
                let ear: Ear? = hasEar ? self.ear : nil
                if holdEar { waiting = done } else { done(ear) }
            },
            later: { [unowned self] seconds, work in
                timers.append((true, seconds, work))
                let i = timers.count - 1
                return { self.timers[i].live = false }
            })
        talk.session = { [unowned self] in session }
    }

    func release() { waiting?(hasEar ? ear : nil) }
    func sound(_ byte: UInt8) { mic.onChunk?(Data([byte, byte])) }
    /// Runs what the microphone and the ear queued for the main thread.
    func settle() async { await Talk.mainTurn() }
}

@MainActor @Test func wordsReachTheSessionAsPartialAndFinal() async {
    let r = Rig()
    r.holdEar = true
    r.talk.start()
    r.sound(1)
    r.sound(2)
    await r.settle()
    #expect(r.ear.fed.isEmpty)
    r.release()
    #expect(r.ear.fed == [Data([1, 1]), Data([2, 2])])  // what he said while the recogniser got ready
    r.ear.onText?("scroll", false)
    r.ear.onText?("scroll down", false)
    r.ear.onText?("scroll down", true)
    r.ear.onText?("click reply", false)
    await r.settle()
    #expect(r.session.heard == ["u_1 scroll false", "u_1 scroll down false", "u_1 scroll down true", "u_2 click reply false"])
    #expect(r.session.active == [true])
}

@MainActor @Test func theSecondPressFinishesTheWordsNotSettledAndClosesTheMicrophone() async {
    let r = Rig()
    r.talk.start()
    r.ear.onText?("send it to", false)
    await r.settle()
    r.mic.tail = Data([9, 9])
    r.ear.onFinish = "send it to Ana"
    r.talk.finish()
    await r.talk.closed()
    #expect(r.session.heard.last == "u_1 send it to Ana true")
    #expect(r.ear.fed.last == Data([9, 9]))  // the word he was in the middle of
    #expect(!r.mic.running && r.ear.stopped && !r.talk.open)
}

@MainActor @Test func the_microphone_stays_open_through_four_quiet_minutes() async {
    let r = Rig()
    r.talk.start()
    #expect(r.timers.filter(\.live).map(\.seconds) == [300])
    r.ear.onText?("hello", false)  // a word just before the fifth minute starts the five again
    await r.settle()
    let live = r.timers.filter(\.live)
    #expect(live.count == 1 && live[0].seconds == 300 && r.talk.open && r.mic.running)
}

@MainActor @Test func quiet_time_does_not_count_while_a_task_runs() async {
    let r = Rig()
    var working = true
    r.talk.keepActive = { working }
    r.talk.start()
    r.timers.filter(\.live)[0].work()  // five quiet minutes pass while a task runs
    await r.settle()
    #expect(r.talk.open && r.mic.running)
    working = false
    r.talk.taskEnded()  // the task ends: five quiet minutes count from here
    let live = r.timers.filter(\.live)
    #expect(live.map(\.seconds) == [300] && r.talk.open)
    live[0].work()
    #expect(!r.talk.open && !r.mic.running)
}

@MainActor @Test func five_quiet_minutes_close_it() async {
    let r = Rig()
    r.talk.start()
    r.ear.onText?("hello", false)
    await r.settle()
    let live = r.timers.filter(\.live)
    #expect(live.count == 1 && live[0].seconds == 300)  // each word starts the five minutes again
    live[0].work()
    #expect(!r.talk.open && !r.mic.running && r.ear.stopped)
    #expect(r.session.active == [true, false])
}

@MainActor @Test func five_quiet_minutes_tell_him_the_microphone_closed_and_a_press_does_not() async {
    let r = Rig()
    var told: [String] = []
    r.talk.onNotice = { told.append($0) }
    r.talk.start(); r.talk.finish()
    await r.talk.closed()
    #expect(told.isEmpty)  // his own second press needs no notice
    r.talk.start()
    r.timers.last { $0.live && $0.seconds == 300 }?.work()
    #expect(told == [Talk.quietClosed] && !r.talk.open)
}

@MainActor @Test func talkSendsWordsHeardBeforeFreefallSpokeAndNeverWordsHeCancelled() async {
    let r = Rig()
    r.talk.start()
    r.ear.onText?("and archive it", false)
    await r.settle()
    r.session.speaking = true  // "Sent." starts before the ear's final comes
    r.ear.onText?("and archive it", true)
    await r.settle()
    #expect(r.session.heard.last == "u_1 and archive it true")
    let old = r.ear.onText
    r.talk.drop()
    r.talk.start()  // the old ear's late words must not reach the new press
    old?("late", true)
    await r.settle()
    #expect(r.session.heard.count == 2, "nothing is sent after a stop")
    let c = Rig()  // Esc twice while there is no session: what was said is forgotten
    var up = false
    c.talk.session = { up ? c.session : nil }
    c.talk.start()
    c.ear.onText?("delete the whole thread", true)
    await c.settle()
    c.talk.drop()
    up = true
    c.talk.sessionReady()
    c.talk.start()
    #expect(c.session.heard.isEmpty)
}

@MainActor @Test func talkClosesTheMicrophoneAndSaysOneSentenceWhenTheEngineIsLost() async {
    let r = Rig()
    var said: [String] = []
    r.talk.onError = { said.append($0) }
    r.talk.start()
    r.ear.onText?("and then", false)
    await r.settle()
    r.talk.engineLost()
    r.talk.engineLost()  // the restart arrives too: still one sentence
    #expect(said == [Talk.engineLost] && !r.talk.open && !r.mic.running && r.ear.stopped)
}

@MainActor @Test func talkKeepsWordsSaidDuringARestartAndSendsThemOnceNeverLater() async {
    let r = Rig()
    var current: FakeSession?
    r.talk.session = { current }
    r.talk.start()
    r.ear.onFinish = "open mail"
    r.talk.finish()
    await r.talk.closed()
    current = r.session
    r.talk.sessionReady()  // the restarted engine proved itself
    #expect(r.session.heard == ["u_1 open mail true"])
    r.session.heard = []
    r.talk.start()  // minutes later, a new request
    #expect(r.session.heard.isEmpty)
}

private struct RecogniserDied: Error {}

/// The recogniser dies half-way: no half sentence runs, the microphone stays open and a new ear gets what comes next.
@MainActor @Test func a_failed_ear_is_replaced_and_hears_the_next_words() async {
    let r = Rig()
    r.talk.start()
    let dead = r.ear
    dead.onText?("send it to", false)
    dead.onError?(RecogniserDied())
    r.holdEar = true  // the replacement is not ready yet
    await r.settle()
    #expect(r.timers.contains { $0.live && $0.seconds == Talk.earSeconds })  // and it may not take longer than the limit
    r.sound(5)
    await r.settle()
    r.release()
    r.ear.onText?("it to Ana", true)  // the rest of that sentence: never run alone
    r.ear.onText?("click reply", true)
    await r.settle()
    #expect(dead.stopped && r.ear !== dead && r.ear.fed == [Data([5, 5])])
    #expect(r.session.heard == ["u_1 send it to false", "u_2 click reply true"])
    #expect(r.talk.open && r.mic.running)
}

/// A slow recogniser is waited for with his sound kept; past the limit he is told once and the microphone closes.
@MainActor @Test func a_slow_ear_still_gets_the_first_words() async {
    let r = Rig()
    r.holdEar = true
    r.talk.start()
    r.sound(1)
    await r.settle()
    #expect(r.timers.filter(\.live).map(\.seconds) == [300, Talk.earSeconds])
    r.release()
    #expect(r.ear.fed == [Data([1, 1])] && !r.timers.filter(\.live).contains { $0.seconds == Talk.earSeconds })
    let s = Rig()
    var said: [String] = []
    s.talk.onError = { said.append($0) }
    s.holdEar = true
    s.talk.start()
    s.timers.first { $0.live && $0.seconds == Talk.earSeconds }?.work()
    #expect(said == [Talk.cantHear] && !s.talk.open && !s.mic.running)
}

@MainActor @Test func an_ear_that_keeps_failing_closes_with_one_sentence() async {
    let r = Rig()
    var said: [String] = []
    r.talk.onError = { said.append($0) }
    r.talk.start()
    r.ear.onError?(RecogniserDied())
    await r.settle()
    #expect(said.isEmpty && r.talk.open)  // the first one is replaced without a word
    r.ear.onError?(RecogniserDied())
    await r.settle()
    #expect(said == [Talk.cantHear] && !r.talk.open && !r.mic.running && r.ear.stopped)
    let n = Rig()  // Dictation off or not allowed: the sentence that says where to switch it on
    n.hasEar = false
    n.talk.onError = { said.append($0) }
    n.talk.start()
    #expect(said.last == Talk.noDictation && !n.talk.open)
}

/// The overlay shows the first 40 characters of what Talk reports: each error must say what is wrong there.
@MainActor @Test func everyListeningErrorSaysItsOwnThingInTheFirstFortyCharacters() async {
    let r = Rig()
    var shown: [String] = []
    r.talk.onError = { shown.append(String($0.prefix(40))) }
    r.mic.permission = .denied
    r.talk.start()
    r.mic.permission = .authorized
    r.talk.start()
    r.mic.onFailure?(NSError(domain: "mic", code: 1))
    await r.settle()
    r.talk.start()
    r.ear.onError?(RecogniserDied())
    await r.settle()
    r.ear.onError?(RecogniserDied())
    await r.settle()
    r.talk.start()
    r.talk.engineLost()
    let starts = ["Microphone is off", "The microphone stopped", "Freefall can't hear you right now", "Freefall lost its engine"]
    #expect(shown.count == starts.count)
    for (text, start) in zip(shown, starts) { #expect(text.hasPrefix(start)) }
}

@MainActor @Test func a_half_sentence_lost_to_a_failed_ear_is_told() async {
    let r = Rig()
    var said: [String] = []
    r.talk.onError = { said.append($0) }
    r.talk.start()
    r.ear.onText?("reply to Ana and say", false)
    r.ear.onError?(RecogniserDied())
    await r.settle()
    #expect(said == [Talk.missed] && r.talk.open && r.mic.running)
}

// "don't close that window" must never become "close that window".
@MainActor @Test func the_rest_of_a_broken_sentence_never_runs_alone() async {
    let r = Rig()
    r.talk.start()
    r.ear.onText?("don't", false)
    r.ear.onError?(RecogniserDied())
    r.ear.onText?("close that window", true)
    r.ear.onText?("close it", true)  // he says it again: new
    await r.settle()
    #expect(r.session.heard == ["u_1 don't false", "u_2 close it true"])
    let n = Rig()  // no rest came before the limit: what he says next is new
    n.talk.start()
    n.ear.onText?("send it", false)
    n.ear.onError?(RecogniserDied())
    await n.settle()
    n.timers.first { $0.live && $0.seconds == Talk.tailSeconds }?.work()
    n.ear.onText?("send it to Ana", true)
    n.ear.onText?("and", false)
    n.ear.onError?(RecogniserDied())
    n.ear.onText?("Stop.", true)  // but a spoken stop always gets through
    await n.settle()
    #expect(n.session.heard.suffix(2) == ["u_3 and false", "u_4 Stop. true"])
}

@MainActor @Test func a_stuck_task_cannot_keep_the_microphone_on_for_ever() async {
    let r = Rig()
    r.talk.keepActive = { true }
    r.talk.start()
    for _ in 0..<2 { r.timers.filter(\.live)[0].work() }
    #expect(r.talk.open)
    r.timers.filter(\.live)[0].work()  // the third five minutes
    #expect(!r.talk.open && !r.mic.running)
}

@MainActor @Test func a_press_while_the_last_words_are_finishing_opens_the_microphone_again() async {
    let r = Rig()
    r.talk.start()
    r.talk.finish()
    r.talk.start()  // the next sentence, before the first one has closed
    await r.talk.closed()
    #expect(r.talk.open && r.mic.running)
}

@MainActor @Test func aStopBeforeTheReopenCancelsItAndTheMicrophoneStaysClosed() async {
    let r = Rig()
    var phases: [Talk.Phase] = []
    r.talk.onPhase = { phases.append($0) }
    r.talk.start()
    r.talk.finish()
    r.talk.start()
    r.talk.finish()  // let go before the first one closed
    await r.talk.closed()
    #expect(!r.talk.open && !r.mic.running && phases == [.listening, .thinking, .listening, .thinking])
}

@MainActor @Test func theTalkKeyWhileConnectingKeepsTheConnectionBeingMade() {
    let app = AppState()
    let rig = Rig()
    app.talk = rig.talk  // a fake: nothing opens the microphone
    app.consent.accept(app.recipients)
    app.brainURL = "not an address"  // a connect() would end in .unreachable, and starts no engine
    app.status = .connecting
    let attempt = app.connectionAttempt
    app.startListening()
    #expect(app.connectionAttempt == attempt && app.status == .connecting && rig.talk.open)
}
