import Darwin
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Starting the local brain the way Freefall.app does. The live tests need the
/// repo's .venv (`make app` or `scripts/install.sh --brain`) and are skipped
/// without it. They bind 127.0.0.1 only and use the scripted demo model, no network call.
@Suite(.serialized) struct BrainProcessTests {
    static let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().path
    static let venvPython = root + "/.venv/bin/python"
    static var hasVenv: Bool { FileManager.default.isExecutableFile(atPath: venvPython) }

    func scratchLog(_ name: String) -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("freefall-test-\(name)-\(UUID().uuidString).log")
    }

    func freePort() -> Int {
        for _ in 0..<20 {
            let p = Int.random(in: 20000...40000)
            if !BrainProcess.listening(host: "127.0.0.1", port: p) { return p }
        }
        return 28765
    }

    /// A brain like the app's, with no key in its inherited environment.
    func repoBrain(_ name: String) -> BrainProcess {
        let b = BrainProcess()
        b.install = BrainLaunch.Install(python: Self.venvPython, root: Self.root)
        b.logURL = scratchLog(name)
        b.baseEnvironment = ProcessInfo.processInfo.environment.filter { !$0.key.hasSuffix("_API_KEY") }
        return b
    }

    /// `ensure` calls back on the main queue; wait for it from any thread.
    func ensure(_ b: BrainProcess, url: String, spec: String) -> BrainProcess.Outcome {
        let lock = NSLock()
        var out: BrainProcess.Outcome?
        b.ensure(brainURL: url, providerSpec: spec) { o in lock.withLock { out = o } }
        let deadline = Date().addingTimeInterval(30)
        while lock.withLock({ out }) == nil, Date() < deadline {
            if Thread.isMainThread { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) } else { Thread.sleep(forTimeInterval: 0.02) }
        }
        return lock.withLock { out } ?? .failed("timeout")
    }

    func ensure(_ b: BrainProcess, port: Int, spec: String) -> BrainProcess.Outcome {
        ensure(b, url: "ws://127.0.0.1:\(port)/v1/session", spec: spec)
    }

    /// argv of a running process (KERN_PROCARGS2), what `ps` shows.
    func arguments(of pid: pid_t) -> [String] {
        var mib = [CTL_KERN, KERN_PROCARGS2, pid]
        var size = 0
        guard sysctl(&mib, 3, nil, &size, nil, 0) == 0 else { return [] }
        var buf = [UInt8](repeating: 0, count: size)
        guard sysctl(&mib, 3, &buf, &size, nil, 0) == 0, size > 4 else { return [] }
        let argc = Int(buf.withUnsafeBytes { $0.load(as: Int32.self) })
        let parts = buf[4..<size].split(separator: 0, omittingEmptySubsequences: true).map { String(decoding: $0, as: UTF8.self) }
        return Array(parts.dropFirst().prefix(argc))  // drop the exec path
    }

    /// A TCP listener standing in for a brain someone else started.
    func foreignListener(port: Int) -> Int32 {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(UInt16(port).bigEndian)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        _ = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
        listen(fd, 4)
        return fd
    }

    @Test func notInstalledSaysWhatToRun() {
        let b = BrainProcess()
        b.install = BrainLaunch.Install(python: "/nonexistent/python", root: "/nonexistent")
        b.bundlePath = "/nonexistent/app/build/Freefall.app"
        b.logURL = scratchLog("missing")
        #expect(b.start(host: "127.0.0.1", port: freePort(), providerSpec: "fake:demo")
            == .failed(BrainLaunch.notInstalledMessage))
        #expect(!b.running)
    }

    @Test func brainThatExitsIsExplained() {
        let b = BrainProcess()
        b.install = BrainLaunch.Install(python: "/usr/bin/false")
        b.bundlePath = "/nonexistent/app/build/Freefall.app"
        b.logURL = scratchLog("exits")
        b.startTimeout = 5
        guard case .failed(let why) = b.start(host: "127.0.0.1", port: freePort(), providerSpec: "fake:demo") else {
            Issue.record("expected a failure")
            return
        }
        #expect(why.contains("brain.log") || why.hasPrefix("The brain stopped"))
        #expect(!b.running)
    }

    @Test func theLogIsKeptAcrossStartsRotatesWhenBigAndNotesHowTheBrainEnded() throws {
        let b = BrainProcess()
        b.install = BrainLaunch.Install(python: "/usr/bin/false")
        b.bundlePath = "/nonexistent/app/build/Freefall.app"
        b.logURL = scratchLog("kept")
        let old = b.logURL.appendingPathExtension("1")
        defer { try? FileManager.default.removeItem(at: b.logURL); try? FileManager.default.removeItem(at: old) }
        try Data("older run\n".utf8).write(to: b.logURL)
        let port = freePort()
        let fd = foreignListener(port: port)  // the start counts as up, so its quick end is reported
        defer { close(fd) }
        #expect(b.start(host: "127.0.0.1", port: port, providerSpec: "fake:demo") == .started)
        func waitForNote() {
            let deadline = Date().addingTimeInterval(5)
            while !b.logTail().contains("exit status 1"), Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
        }
        waitForNote()
        let text = String(decoding: try Data(contentsOf: b.logURL), as: UTF8.self)
        #expect(text.hasPrefix("older run\n") && text.contains("exit status 1"))
        try Data(count: BrainProcess.logLimit + 1).write(to: b.logURL)
        #expect(b.start(host: "127.0.0.1", port: port, providerSpec: "fake:demo") == .started)
        waitForNote()
        #expect(FileManager.default.fileExists(atPath: old.path))
        #expect((try Data(contentsOf: b.logURL)).count < BrainProcess.logLimit)
    }

    @Test func aBrainSomeoneElseRunsIsLeftAlone() {
        let b = BrainProcess()
        b.logURL = scratchLog("foreign")
        let port = freePort()
        let fd = foreignListener(port: port)
        defer { close(fd) }
        #expect(ensure(b, port: port, spec: "claude-plan:x") == .alreadyRunning)
        #expect(!b.running && b.process == nil)
        // A remote brain: same.
        #expect(ensure(b, url: "wss://brain.example.com/v1/session", spec: "claude-plan:x") == .alreadyRunning)
        #expect(b.process == nil)
    }

    @Test(.enabled(if: BrainProcessTests.hasVenv)) func startsTheRepoBrainAndStopsIt() {
        let b = repoBrain("live")
        let port = freePort()
        let out = b.start(host: "127.0.0.1", port: port, providerSpec: "fake:demo")
        #expect(out == .started, "log: \(b.logTail())")
        #expect(b.running && b.spec == "fake:demo")
        #expect(BrainProcess.listening(host: "127.0.0.1", port: port))
        #expect(b.logTail().contains("provider=fake:demo"))
        b.stop()
        #expect(!b.running)
        Thread.sleep(forTimeInterval: 0.3)
        #expect(!BrainProcess.listening(host: "127.0.0.1", port: port))
    }

    @Test(.enabled(if: BrainProcessTests.hasVenv)) func aChangedSpecRestartsOurBrain() throws {
        let b = repoBrain("restart")
        let port = freePort()
        #expect(ensure(b, port: port, spec: "fake:demo") == .started)
        let first = try #require(b.process?.processIdentifier)
        #expect(ensure(b, port: port, spec: "fake:demo") == .started)
        #expect(b.process?.processIdentifier == first, "same spec, same brain")
        #expect(ensure(b, port: port, spec: "fake:other") == .started)
        #expect(b.process?.processIdentifier != first, "a new spec restarts the brain")
        let attrs = try FileManager.default.attributesOfItem(atPath: b.logURL.path)
        #expect((attrs[.posixPermissions] as? Int) == 0o600)
        b.stop()
    }

    @Test(.enabled(if: BrainProcessTests.hasVenv)) func brainExitsWhenTheAppGoesAway() throws {
        let b = repoBrain("orphan")
        let port = freePort()
        #expect(b.start(host: "127.0.0.1", port: port, providerSpec: "fake:demo") == .started)
        let p = try #require(b.process)
        b.simulateAppExit()  // what a crash or force quit does to the pipe
        let deadline = Date().addingTimeInterval(5)
        while p.isRunning, Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
        #expect(!p.isRunning, "an orphaned brain would block the port")
        b.stop()
    }
}
