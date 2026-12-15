import Foundation
import FreefallCore

/// The two problems only the app can see (the engine is down, nothing was heard), appended to the same
/// ~/.freefall/issues.jsonl the engine writes. A failure here loses the line and nothing else.
final class IssueLog: @unchecked Sendable {
    enum Kind: String { case engineDown = "engine_down", notHeard = "not_heard" }

    /// Writes nothing: what every AppState starts with, so tests never touch the real file.
    static let off = IssueLog(file: nil)
    static let standard = IssueLog(file: URL(fileURLWithPath: NSHomeDirectory() + "/.freefall/issues.jsonl"))

    private let file: URL?
    private let build: String
    private let queue = DispatchQueue(label: "freefall.issues", qos: .utility)
    private var lastWritten: [String: Date] = [:]  // only touched on the queue

    init(file: URL?, build: String = Freefall.version) {
        self.file = file
        self.build = build
    }

    /// Returns at once; the line is built and written on the log's own queue.
    func note(_ kind: Kind, _ why: String, at now: Date = Date()) {
        guard let file else { return }
        queue.async { [self] in
            let key = kind.rawValue + "|" + why
            lastWritten = lastWritten.filter { now.timeIntervalSince($0.value) < 10 }
            guard lastWritten[key] == nil else { return }  // the same problem again within 10 s
            lastWritten[key] = now
            let why = String(Self.withoutQuotes(why).prefix(300))
            let row: [String: Any] = ["at": ISO8601DateFormatter().string(from: now), "build": build, "from": "app", "kind": kind.rawValue,
                                      "app": "", "asked": "", "why": why, "run": "", "elements": NSNull()]
            guard var line = try? JSONSerialization.data(withJSONObject: row, options: [.withoutEscapingSlashes]) else { return }
            line.append(10)
            Self.append(line, to: file)
        }
    }

    /// Waits for what is queued, for half a second at most: used when the app quits.
    func flush() {
        let done = DispatchGroup()
        queue.async(group: done) {}
        _ = done.wait(timeout: .now() + 0.5)
    }

    /// Text between quotes is his own words or typing; it never goes into the file.
    private static func withoutQuotes(_ text: String) -> String {
        text.replacingOccurrences(of: "[\"“][^\"”]*[\"”]", with: "\"…\"", options: .regularExpression)
    }

    /// One write for the whole line; never follows a link, never waits on a pipe, never leaves half a line.
    private static func append(_ line: Data, to file: URL) {
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true,
                                                 attributes: [.posixPermissions: 0o700])
        let fd = open(file.path, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0o600)
        guard fd >= 0 else { return }
        defer { close(fd) }
        fchmod(fd, 0o600)
        var end: stat = stat()
        var last: UInt8 = 10
        if fstat(fd, &end) == 0, end.st_size > 0 { pread(fd, &last, 1, end.st_size - 1) }
        let bytes = (last == 10 ? Data() : Data([10])) + line  // a torn last line must not swallow this one
        let wrote = bytes.withUnsafeBytes { write(fd, $0.baseAddress, bytes.count) }
        if wrote > 0, wrote < bytes.count { ftruncate(fd, end.st_size) }  // a full disk: drop the torn tail
    }
}
