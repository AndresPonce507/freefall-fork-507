import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// C12 on the client: nothing leaves, and nothing from the brain runs, until its proof checks out. Offline.
@Suite(.serialized) struct BrainProofSessionTests {
    static let token = String(repeating: "ab", count: 32)
    final class Heard { var connected = 0, labels = 0; var gone: [String] = [] }
    let label = Envelope(type: EventType.labelUpdated, ts: 0, data: .object(["label": .string("Working")]))
    func open(_ token: String?, timeout: TimeInterval = 5, alive: Bool = true) -> (ClientSession, Heard) {
        var c = SessionConfig(); c.captureEnabled = false; c.brainToken = token; c.brainAlive = { alive }
        let s = ClientSession(config: c), h = Heard(); s.proofTimeout = timeout
        s.events.connected = { _ in h.connected += 1 }; s.events.label = { _ in h.labels += 1 }
        s.events.disconnected = { h.gone.append($0) }; s.opened()
        return (s, h)
    }

    func created(_ proof: String?) -> Envelope {
        var d: [String: JSONValue] = ["session": .string("s_1")]
        if let proof { d["proof"] = .string(proof) }
        return Envelope(type: EventType.sessionCreated, ts: 0, data: .object(d))
    }

    static func makeStub(_ body: String) throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("stub-\(UUID().uuidString).sh")
        try "#!/bin/sh\n\(body)\n".write(to: url, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: url.path)
        return url
    }

    @Test func theRightProofConnectsAndWhatWasQueuedGoesOut() throws {
        let (s, h) = open(Self.token)
        defer { s.close() }
        s.sendText("queued before the proof"); s.handle(label)
        #expect(s.connection.sentEvents == 1 && h.labels == 0 && s.stateTimer == nil, "only session.create has left")
        s.handle(created(BrainProof.proof(token: Self.token, nonce: try #require(s.handshake.nonce))))
        #expect(h.connected == 1 && s.connection.sentEvents == 2 && s.stateTimer != nil)
        s.handle(label); #expect(h.labels == 1)
    }

    @Test func aWrongMissingOrReplayedProofSendsNothingAndSaysWhy() throws {
        let (silent, heard) = open(Self.token)
        silent.connection.answeredWrongly = true  // answered, but not even a WebSocket
        silent.brainClosed("There was a bad response from the server.")
        #expect(heard.gone == [BrainProof.refusal])
        let (dead, d) = open(Self.token, alive: false)  // the right proof, but our engine died
        dead.handle(created(BrainProof.proof(token: Self.token, nonce: try #require(dead.handshake.nonce))))
        #expect(d.connected == 0 && d.gone == [BrainProof.refusal])
        let replay = BrainProof.proof(token: Self.token, nonce: try #require(BrainHandshake(token: Self.token).nonce))  // an earlier connection's nonce
        for bad in [replay, nil, "not hex", BrainProof.proof(token: "wrong", nonce: "x")] {
            let (s, h) = open(Self.token)
            s.sendText("secret request"); s.sendAudio(Data([1, 2]), seq: 1)
            s.handle(created(bad)); s.handle(label)
            #expect(h.connected == 0 && h.labels == 0 && h.gone == [BrainProof.refusal], "\(bad ?? "nil")")
            #expect(s.connection.sentEvents == 1 && s.connection.sentFrames == 0 && s.stateTimer == nil)
            s.sendText("later"); #expect(s.connection.sentEvents == 1)
        }
    }

    @Test func noAnswerWithinTheDeadlineGivesUp() {
        #expect(BrainProof.timeout == 5)
        let (s, h) = open(Self.token, timeout: 0.05)
        let end = Date().addingTimeInterval(60)  // the outer limit only makes a real hang end
        while h.gone.isEmpty, Date() < end { Thread.sleep(forTimeInterval: 0.01) }
        #expect(h.gone == [BrainProof.noAnswer] && s.connection.sentEvents == 1)
    }

    @Test func aCrashedEngineSaysNoAnswerAndTheMessagesStayHonest() {
        let (crashed, c) = open(Self.token)
        crashed.brainClosed("Could not connect to the server.")
        #expect(c.gone == [BrainProof.noAnswer] && BrainProof.refusal.contains("turn off Start brain automatically in Settings") && !BrainProof.noAnswer.contains("Another program"))
    }

    @Test func aDeadBrainsTokenIsNeverAskedForAgain() throws {
        let helper = BrainProcessTests(), port = helper.freePort()
        let squatter = helper.foreignListener(port: port)  // holds the port, as one that takes it after the kill does
        defer { close(squatter) }
        let b = BrainProcess()
        b.install = BrainLaunch.Install(python: try Self.makeStub("exec sleep 60").path)
        b.logURL = helper.scratchLog("dead")
        defer { b.stop() }
        #expect(b.start(host: "127.0.0.1", port: port, providerSpec: "fake:demo") == .started)
        let stolen = try #require(b.token)  // any program of his can read it from the brain's environment
        #expect(b.proofToken == stolen)
        kill(try #require(b.process?.processIdentifier), SIGKILL)
        let end = Date().addingTimeInterval(5); while b.running, Date() < end { Thread.sleep(forTimeInterval: 0.02) }
        #expect(helper.ensure(b, port: port, spec: "fake:demo") == .alreadyRunning)
        #expect(b.proofToken != stolen && b.proofToken != b.proofToken, "the dead brain's token, or one fixed value, is still asked for")
    }

    @Test func aBrainHeRunsHimselfConnectsWithoutAProof() {
        let (s, h) = open(nil)
        defer { s.close() }
        #expect(s.handshake.nonce == nil)
        s.handle(created(nil)); s.sendText("hi")
        #expect(h.connected == 1 && s.connection.sentEvents == 2 && h.gone.isEmpty)
        s.brainClosed("lost")
        #expect(h.gone == ["lost"])
    }

    @Test func theTokenReachesOnlyTheChildEnvironment() throws {
        let log = FileManager.default.temporaryDirectory.appendingPathComponent("stub-\(UUID().uuidString).log")
        let b = BrainProcess()
        b.install = BrainLaunch.Install(python: try Self.makeStub("echo \"args=$*\"\necho \"token=$FREEFALL_APP_TOKEN\"\nexit 1").path)
        b.logURL = log; b.startTimeout = 5
        guard case .failed(let why) = b.start(host: "127.0.0.1", port: 1, providerSpec: "fake:demo") else { Issue.record("expected a failure"); return }
        let text = try String(contentsOf: log, encoding: .utf8)
        let token = try #require(text.components(separatedBy: "token=").last?.trimmingCharacters(in: .whitespacesAndNewlines))
        #expect(token.count == 64 && !text.components(separatedBy: "\n")[0].contains(token), "env only, never arguments")
        #expect(!why.contains(token) && b.token == nil)
    }

    @Test(.enabled(if: BrainProcessTests.hasVenv)) func theRealBrainProvesItselfAndARestartChangesTheToken() throws {
        let helper = BrainProcessTests(), b = helper.repoBrain("proof")
        defer { b.stop() }
        var tokens: [String] = []
        for _ in 0..<2 {
            let port = helper.freePort(), c = BrainConnection(url: URL(string: "ws://127.0.0.1:\(port)/v1/session")!)
            #expect(b.start(host: "127.0.0.1", port: port, providerSpec: "fake:demo") == .started, "\(b.logTail())")
            let nonce = BrainProof.makeNonce(), lock = NSLock(); var got: String?
            c.onOpen = { c.send(Envelope(type: EventType.sessionCreate, ts: 0, data: .object(["nonce": .string(nonce)])), hello: true) }
            c.onEvent = { e in if e.type == EventType.sessionCreated, case .object(let o) = e.data { lock.withLock { got = BrainProof.proof(in: o) } } }
            c.connect()
            let end = Date().addingTimeInterval(10)
            while lock.withLock({ got }) == nil, Date() < end { Thread.sleep(forTimeInterval: 0.02) }
            c.close()
            #expect(BrainProof.verify(lock.withLock { got }, token: try #require(b.token), nonce: nonce))
            #expect(tokens.allSatisfy { !BrainProof.verify(lock.withLock { got }, token: $0, nonce: nonce) })
            tokens.append(b.token!); b.stop()
        }
    }
}
