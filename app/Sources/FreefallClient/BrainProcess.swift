import Darwin
import Foundation
import FreefallCore

/// Starts the local brain when nothing listens on the brain port, and stops it
/// when the app quits. No key is read or handed over: the brain thinks with the
/// Claude plan. Output goes to ~/Library/Logs/Freefall/brain.log. The child
/// exits when the app goes away (its stdin closes), so a crash never leaves one behind.
public final class BrainProcess {
    public enum Outcome: Equatable {
        case alreadyRunning  // someone else's brain answered; we use it as is
        case started
        case failed(String)  // plain words for the UI
    }

    /// Our brain ended on its own (a crash, a kill from outside), not because this class stopped it.
    /// `lastLine` is the last line of its output, tokens removed. Called once, on the main queue.
    public struct Exit: Equatable { public let lastLine: String }
    public var onExit: ((Exit) -> Void)?

    public private(set) var process: Process?
    private var launch: Launch?
    private var retired = false
    private var logFrom = 0  // where this launch's own output starts in the log
    public private(set) var spec: String?
    /// What the brain we started must prove it holds. Handed over in its environment only.
    private(set) var token: String?
    /// The token to ask for: ours while our brain still runs, else one nobody holds. A program
    /// that listens on the port, or that read a dead brain's token from its environment, never passes.
    public var proofToken: String { (running ? token : nil) ?? BrainProof.makeToken() }
    private var stdinPipe: Pipe?
    public var startTimeout: TimeInterval = 25
    /// Overrides for tests; the app uses the defaults.
    public var install: BrainLaunch.Install? = BrainProcess.readInstall()
    public var bundlePath = Bundle.main.bundlePath
    public var logURL = BrainProcess.defaultLogURL
    public var baseEnvironment = ProcessInfo.processInfo.environment
    let queue = DispatchQueue(label: "ai.freefall.brain")

    public static let logLimit = 5_000_000  // past this the log moves to brain.log.1

    public static var defaultLogURL: URL {
        let dir = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Logs/Freefall")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("brain.log")
    }

    /// ~/Library/Application Support/Freefall/brain.json, written by `make app`.
    public static var installURL: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Freefall/brain.json")
    }

    public static func readInstall() -> BrainLaunch.Install? {
        guard let d = try? Data(contentsOf: installURL) else { return nil }
        return try? JSONDecoder().decode(BrainLaunch.Install.self, from: d)
    }

    static var uvCandidates: [String] {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        return [home + "/.local/bin/uv", "/opt/homebrew/bin/uv", "/usr/local/bin/uv", home + "/.cargo/bin/uv"]
    }

    public init() {}

    /// Tells one launch's end apart from a stop on purpose, and from a failed start (that one is
    /// reported through `Outcome`): it reports only once armed, which happens when the start succeeded.
    private final class Launch {
        let secrets: [String]
        private let lock = NSLock()
        private var armed = false, quiet = false, ended = false, told = false
        init(secrets: [String]) { self.secrets = secrets }
        private func due() -> Bool {
            guard armed, !quiet, ended, !told else { return false }
            told = true
            return true
        }
        func processEnded() -> Bool { lock.withLock { ended = true; return due() } }
        func arm() -> Bool { lock.withLock { armed = true; return due() } }
        func silence() { lock.withLock { quiet = true } }
    }

    private func report(_ l: Launch, _ p: Process) {
        let tail = BrainLaunch.redact(logTail(), secrets: l.secrets)
        let last = tail.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.last { !$0.isEmpty } ?? ""
        let how = p.terminationReason == .exit ? "exit status \(p.terminationStatus)" : "signal \(p.terminationStatus)"
        if let h = openLog() {
            try? h.write(contentsOf: Data("\n[Freefall] The brain ended: \(how)\n".utf8))
            try? h.close()
        }
        let exit = Exit(lastLine: String(last.prefix(160)))
        DispatchQueue.main.async { [weak self] in self?.onExit?(exit) }
    }

    public var running: Bool { process?.isRunning == true }

    /// True when something accepts TCP connections on host:port.
    public static func listening(host: String, port: Int) -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { close(fd) }
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(UInt16(port).bigEndian)
        addr.sin_addr.s_addr = inet_addr(host == "::1" ? "127.0.0.1" : host)
        let r = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        return r == 0
    }

    /// Make sure a brain answers at `brainURL`. Starts one with `providerSpec`
    /// when the URL is local and nothing listens; restarts our own child when
    /// the spec changed. Calls `done` on the main queue.
    public func ensure(brainURL: String, providerSpec: String, done: @escaping (Outcome) -> Void) {
        guard let ep = BrainLaunch.localEndpoint(brainURL) else {
            DispatchQueue.main.async { done(.alreadyRunning) }  // remote brain: not ours to start
            return
        }
        queue.async { [self] in
            if running && spec != providerSpec { stopNow() }
            if Self.listening(host: ep.host, port: ep.port) {
                let mine = running
                DispatchQueue.main.async { done(mine ? .started : .alreadyRunning) }
                return
            }
            let outcome = start(host: ep.host, port: ep.port, providerSpec: providerSpec)
            DispatchQueue.main.async { done(outcome) }
        }
    }

    func start(host: String, port: Int, providerSpec: String) -> Outcome {
        guard !retired else { return .failed("Freefall is closing.") }
        let cmd: BrainLaunch.Command
        do {
            cmd = try BrainLaunch.command(
                install: install ?? Self.readInstall(), bundlePath: bundlePath, uvCandidates: Self.uvCandidates,
                host: host, port: port, providerSpec: providerSpec,
                exists: { FileManager.default.fileExists(atPath: $0) })
        } catch {
            return .failed(BrainLaunch.notInstalledMessage)
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: cmd.executable)
        p.arguments = cmd.arguments
        let fresh = BrainProof.makeToken()  // new for every start, so a restarted brain is never mistaken for the old one
        var env = BrainLaunch.childEnvironment(base: baseEnvironment)
        env["FREEFALL_APP_TOKEN"] = fresh
        p.environment = env
        if let h = openLog() {
            logFrom = Int((try? h.seekToEnd()) ?? 0)
            p.standardOutput = h
            p.standardError = h
        }
        let launched = Launch(secrets: [fresh])
        p.terminationHandler = { [weak self] done in
            if launched.processEnded() { self?.report(launched, done) }
        }
        let pipe = Pipe()  // we keep the write end; it closes when this app exits
        p.standardInput = pipe
        do {
            try p.run()
        } catch {
            return .failed("Could not start the brain (\(cmd.executable)): \(error.localizedDescription)")
        }
        process = p
        launch?.silence()  // a late exit of the older launch must not stop this one
        launch = launched
        spec = providerSpec
        token = fresh
        stdinPipe = pipe
        let deadline = Date().addingTimeInterval(startTimeout)
        while Date() < deadline {
            if Self.listening(host: host, port: port) {
                if launched.arm() { report(launched, p) }
                return .started
            }
            if !p.isRunning { break }
            Thread.sleep(forTimeInterval: 0.2)
        }
        let tail = BrainLaunch.redact(logTail(), secrets: [fresh])
        stopNow()
        return .failed(BrainLaunch.explain(logTail: tail, port: port))
    }

    /// The app went away without quitting cleanly (tests only): close the
    /// brain's stdin as a crash would, and forget the child.
    func simulateAppExit() {
        try? stdinPipe?.fileHandleForWriting.close()
        stdinPipe = nil
    }

    /// Appends (the earlier runs stay), owner-only (0600) since it holds what the brain said; a log past `logLimit` is moved aside first.
    private func openLog() -> FileHandle? {
        let fm = FileManager.default
        if ((try? fm.attributesOfItem(atPath: logURL.path))?[.size] as? Int ?? 0) > Self.logLimit {
            let old = logURL.appendingPathExtension("1")
            try? fm.removeItem(at: old)
            try? fm.moveItem(at: logURL, to: old)
        }
        let fd = open(logURL.path, O_WRONLY | O_APPEND | O_CREAT, 0o600)
        return fd < 0 ? nil : FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    }

    func logTail(bytes: Int = 4000) -> String {
        guard let d = try? Data(contentsOf: logURL) else { return "" }
        return String(decoding: d.dropFirst(min(logFrom, d.count)).suffix(bytes), as: UTF8.self)
    }

    func stopNow() {
        guard let p = process else { return }
        launch?.silence()
        launch = nil
        if p.isRunning {
            p.terminate()
            let deadline = Date().addingTimeInterval(3)
            while p.isRunning, Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
        }
        try? stdinPipe?.fileHandleForWriting.close()
        stdinPipe = nil
        process = nil
        spec = nil
        token = nil
    }

    /// Stop the brain we started (no-op for a brain someone else runs).
    public func stop() { queue.sync { stopNow() } }

    /// The app is quitting: stop the brain, and never start one again, even for a start already queued.
    public func shutdown() { queue.sync { retired = true; stopNow() } }
}
