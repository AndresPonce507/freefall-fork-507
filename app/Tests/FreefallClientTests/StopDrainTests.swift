import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

@Suite(.serialized) final class StopDrainTests {
    let s = ClientSession(config: SessionConfig())
    var launches = 0
    init() {
        s.executor.frontmostPID = { nil }; s.executor.openedPID = { _ in nil }; s.executor.hasWindow = { _ in false }
        s.executor.openSleep = { _ in }; s.executor.performOpen = { [unowned self] _, _ in launches += 1; return nil }
        s.executor.resolveOpen = { _ in .app(path: "/tmp/FixtureApp.app") }
    }
    @MainActor func run(_ line: String, _ mode: String, stop: Bool = false) {
        let slowCall = DispatchSemaphore(value: 0); s.work.async { slowCall.wait() }
        s.queue = [WireCommand(cmdID: "c", line: line, frameSeq: nil, mode: mode)]; s.pump()
        if stop { s.userStop() }
        slowCall.signal(); s.work.sync {}
    }
    @MainActor @Test func aCommandQueuedBehindASlowCallDoesNotPostAfterStopAndTheNextOneRuns() throws {
        run(#"type "hi""#, "dry-run", stop: true)
        #expect(try #require(s.simulation.poster as? RecordingPoster).log.count == 0)
        s.resumeInput(); run(#"open "FixtureApp""#, "background")
        #expect(launches == 1)
    }
    @MainActor @Test func aStopBetweenTheHandOffAndTheOpenWaitingStillStopsTheOpen() {
        s.executor.resolveOpen = { [unowned self] _ in s.executor.stopOpen(); return .app(path: "/tmp/FixtureApp.app") }
        run(#"open "FixtureApp""#, "background")
        #expect(launches == 0)
    }
    @Test func anElementCommandWhoseAXWorkIsSlowActsOnNothingAfterStop() {
        let poster = RecordingPoster(), e = Executor(mode: .drive, targetApp: "FixtureApp", poster: poster)
        e.frontmostPID = { 42 }
        var checks = 0  // the first check passes; Stop lands before the keys
        let typed = e.typeIntoElement("Jev", pid: 42, mapping: nil, live: { checks += 1; return checks < 2 }, focus: { true }, axInsert: { nil },
                                      clickCenter: { Issue.record("no click"); return ExecOutcome(ok: true, via: "x") })
        let p = Executor(mode: .dryRun); p.frontmostPID = { 1 }
        let snap = ElementSnapshot(role: "AXButton", name: "Send", frame: [0, 0, 10, 10], enabled: true, pid: 1)
        let pressed = p.executeElement(.pressElement(n: 1), node: .application(pid: 1), expected: snap, mapping: nil, front: 1, live: { false })  // Stop lands in the re-read
        #expect(typed.error == "stopped" && pressed.error == "stopped" && poster.log.isEmpty)
    }
    @Test func anOlderOpensLateWindowWaitCannotSteerTheNewTask() {
        let e = s.executor; var looks = 0
        e.openedPID = { _ in 42 }; e.hasWindow = { _ in looks >= 3 }
        e.openSleep = { _ in looks += 1; if looks == 1 { e.stopOpen(); e.openStop.arm() } }  // the next open arms mid-wait
        #expect(!e.execute(.open(target: "x"), mapping: nil).ok && e.opened == nil)
    }
}
