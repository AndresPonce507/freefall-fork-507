import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// A fake engine (a shell script that listens and logs its token) stands in for the Python one; the 30-second rule runs on a fake clock.
@Suite(.serialized) struct EngineCareTests {
    final class Clock { var t = Date(timeIntervalSince1970: 1_000_000) }

    func wait(_ what: String, _ ok: () -> Bool) {
        let end = Date().addingTimeInterval(30)
        while !ok(), Date() < end {
            if Thread.isMainThread { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) } else { Thread.sleep(forTimeInterval: 0.02) }
        }
        #expect(ok(), "gave up waiting for \(what)")
    }

    func fakeEngine() throws -> BrainProcess {
        let stub = try BrainProofSessionTests.makeStub("""
        while [ $# -gt 0 ]; do [ "$1" = "--port" ] && PORT=$2; shift; done
        echo "engine fatal: token $FREEFALL_APP_TOKEN"
        exec /usr/bin/python3 -c "import socket,sys,time; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(('127.0.0.1',int(sys.argv[1]))); s.listen(5); time.sleep(600)" $PORT
        """)
        let b = BrainProcess()
        b.install = BrainLaunch.Install(python: stub.path)
        b.logURL = FileManager.default.temporaryDirectory.appendingPathComponent("engine-\(UUID().uuidString).log")
        b.baseEnvironment = ["PATH": "/usr/bin:/bin"]
        return b
    }

    func freePort() -> Int { (20000...40000).shuffled().first { !BrainProcess.listening(host: "127.0.0.1", port: $0) } ?? 28766 }

    /// Wires what AppState does: start the engine again on `.restart`, say `engineIsUp` when it listens.
    final class Harness {
        let b: BrainProcess, care: EngineCare, port: Int, lock = NSLock()
        var events: [EngineCare.Event] = [], starts = 0
        init(_ b: BrainProcess, _ clock: Clock, port: Int) {
            self.b = b; self.port = port
            care = EngineCare(brain: b, now: { clock.t })
            care.onEvent = { [self] e in lock.withLock { events.append(e) }; if e == .restart { start() } }
        }
        func start(done: (() -> Void)? = nil) {
            lock.withLock { starts += 1 }
            b.ensure(brainURL: "ws://127.0.0.1:\(port)/v1/session", providerSpec: "fake:demo") { [self] o in
                if o == .started { care.engineIsUp() }
                done?()
            }
        }
        var seen: [EngineCare.Event] { lock.withLock { events } }
        var started: Int { lock.withLock { starts } }
    }

    @Test func anEngineThatDiesOnItsOwnIsReportedOnceAndStartedAgain() throws {
        let h = Harness(try fakeEngine(), Clock(), port: freePort())
        defer { h.b.shutdown() }
        var up = false; h.start { up = true }
        wait("the first start") { up }
        let first = try #require(h.b.process?.processIdentifier)
        kill(first, SIGKILL)
        wait("the restart") { h.seen.count == 2 }
        #expect(h.seen == [.restart, .running("Freefall's engine stopped and is running again.")])
        #expect(h.started == 2 && h.b.process?.processIdentifier != first && BrainProcess.listening(host: "127.0.0.1", port: h.port))
        h.b.stop()  // on purpose: not a crash, so no third event
        #expect(h.seen.count == 2)
    }

    @Test func aSecondDeathWithin30SecondsIsNotStartedAgain() throws {
        let clock = Clock()
        let h = Harness(try fakeEngine(), clock, port: freePort())
        defer { h.b.shutdown() }
        var up = false; h.start { up = true }
        wait("the first start") { up }
        kill(try #require(h.b.process?.processIdentifier), SIGKILL)
        wait("the restart") { h.seen.count == 2 }
        clock.t.addTimeInterval(20)
        kill(try #require(h.b.process?.processIdentifier), SIGKILL)
        wait("the give-up") { h.seen.count == 3 }
        guard case .gaveUp(let why) = h.seen[2] else { Issue.record("expected a give-up"); return }
        #expect(why.hasPrefix("Freefall's engine keeps stopping.") && why.contains("engine fatal"))
        #expect(!why.contains(h.b.token ?? "-") && why.contains("[redacted]"))
        #expect(h.started == 2, "no third start")
        let spaced = Clock(), c = EngineCare(brain: BrainProcess(), now: { spaced.t })  // 31 seconds apart: two separate crashes, both started again
        var said: [EngineCare.Event] = []
        c.onEvent = { said.append($0) }
        c.died(.init(lastLine: "x")); spaced.t.addTimeInterval(31); c.died(.init(lastLine: "x"))
        #expect(said == [.restart, .restart])
    }

    @Test func whatIsSaidWhileTheEngineRestartsIsKeptTenSecondsAndWaitsForTheHello() {
        let clock = Clock()
        let box = Outbox<String>(now: { clock.t })
        box.hold("too old"); clock.t.addTimeInterval(11)
        box.hold("one"); clock.t.addTimeInterval(4)
        box.hold("two")
        var sent: [String] = []
        box.release { sent.append($0) }; #expect(sent == ["one", "two"])
        box.release { sent.append($0) }; #expect(sent == ["one", "two"], "handed over once")
        // Nothing leaves before the hello; the end of what he said is still there when it does.
        let c = BrainConnection(url: URL(string: "ws://127.0.0.1:9/v1/session")!)
        c.connect()
        defer { c.close() }
        for i in 0..<75 { c.send(media: MediaFrame(kind: .pcm16, ts: 0, seq: UInt32(i), payload: Data([1, 1]))) }
        c.send(Envelope(type: "input.audio.end", ts: 0, data: .object([:])))
        #expect(c.sentEvents == 0)
        c.send(Envelope(type: "session.create", ts: 0, data: .object([:])), hello: true)
        #expect(c.sentEvents == 2)
    }

    @Test func quittingDuringARestartStartsNothing() throws {
        let b = try fakeEngine()
        var exits = 0; b.onExit = { _ in exits += 1 }; b.shutdown()
        let out = b.start(host: "127.0.0.1", port: freePort(), providerSpec: "fake:demo")
        #expect(out == .failed("Freefall is closing.") && b.process == nil && !b.running && exits == 0)
    }
}
