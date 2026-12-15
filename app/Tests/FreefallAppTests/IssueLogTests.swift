import Foundation
import Testing
@testable import FreefallApp

private func tempFolder() -> URL {
    FileManager.default.temporaryDirectory.appendingPathComponent("issues-\(UUID().uuidString)")
}

private func rows(_ file: URL) -> [[String: Any]] {
    let text = (try? String(contentsOf: file, encoding: .utf8)) ?? ""
    return text.split(separator: "\n").compactMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any] }
}

@MainActor @Test func an_engine_or_microphone_failure_lands_in_the_problem_list() throws {
    let root = tempFolder()
    defer { try? FileManager.default.removeItem(at: root) }
    let file = root.appendingPathComponent(".freefall/issues.jsonl")  // the folder does not exist yet
    let app = AppState()
    app.issues = IssueLog(file: file, build: "t1")
    for _ in 0..<1000 { app.talk.onError(Talk.micFailed) }  // the same failure in a loop is one line
    app.engineEvent(.gaveUp("Freefall's engine keeps stopping. Last said \"open my bank\""))
    app.label = .working
    app.engineLost()  // he is told as well; the line is the engine's, not the microphone's
    app.talkError = "Dictation hears English only on this Mac."  // a notice, not a failure
    app.issues.flush()
    let got = rows(file)
    try #require(got.map { $0["kind"] as? String } == ["not_heard", "engine_down", "engine_down"])
    #expect(Set(got[0].keys) == ["at", "build", "from", "kind", "app", "asked", "why", "run", "elements"])
    #expect(got[0]["from"] as? String == "app" && got[0]["build"] as? String == "t1" && got[0]["why"] as? String == Talk.micFailed)
    #expect(!(got[1]["why"] as? String ?? "").contains("bank"), "his own words went into the file")
    let mode = try FileManager.default.attributesOfItem(atPath: file.path)[.posixPermissions] as? Int
    #expect(mode == 0o600)
}

@MainActor @Test func a_file_that_cannot_be_written_changes_nothing() throws {
    let root = tempFolder()
    defer { try? FileManager.default.removeItem(at: root) }
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    let victim = root.appendingPathComponent("victim.txt")
    try "mine".write(to: victim, atomically: true, encoding: .utf8)
    let link = root.appendingPathComponent("linked.jsonl")
    try FileManager.default.createSymbolicLink(at: link, withDestinationURL: victim)
    let pipe = root.appendingPathComponent("pipe.jsonl")
    #expect(mkfifo(pipe.path, 0o600) == 0)
    let app = AppState()
    app.talkError = "The microphone stopped. Press the shortcut to try again."
    for bad in [link, pipe, root] {  // a planted link, a pipe nobody reads, a folder where the file should be
        app.issues = IssueLog(file: bad, build: "t1")
        app.talk.onError(Talk.micFailed)
        app.issues.flush()
    }
    #expect(try String(contentsOf: victim, encoding: .utf8) == "mine")
    #expect(app.talkError == "The microphone stopped. Press the shortcut to try again." && app.label == .idle)
}
