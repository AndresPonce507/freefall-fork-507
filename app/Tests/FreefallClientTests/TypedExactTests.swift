import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Typing lands in the app the task is using and is read back. Offline: fake apps and fields, nothing is posted or focused.
@Suite struct TypedExactTests {
    func quietTyping() -> TypingEnv { TypingEnv(isSecureField: { _ in true }, focusedText: { _ in nil }) }

    @Test func keysStayInTheAppTheTaskUsesAndFollowAnOpen() {
        let poster = RecordingPoster()
        let e = Executor(mode: .background, poster: poster)
        e.preferAX = false
        e.typing = quietTyping()
        var front: pid_t = 10
        e.frontmostPID = { front }
        e.taskApp = TaskApp(pid: 10, at: e.clock.now())
        front = 30  // he switched apps
        let refused = e.execute(.type(text: "hi"), mapping: nil)
        #expect(!refused.ok && refused.error?.hasPrefix("off_target_app") == true && poster.log.isEmpty)
        e.resolveOpen = { _ in .app(path: "/Applications/Notes.app") }
        e.performOpen = { _, _ in nil }
        e.openedPID = { _ in 77 }
        e.hasWindow = { _ in true }
        #expect(e.execute(.open(target: "Notes"), mapping: nil).ok)
        #expect(e.execute(.type(text: "hi"), mapping: nil).ok && !poster.log.isEmpty && poster.log.allSatisfy { $0.1 == .process(77) })
    }

    @Test func driveTypesThroughTheFieldWhenItTakesTheTextAndByKeysWhenNot() {
        let poster = RecordingPoster()
        let e = Executor(mode: .drive, poster: poster)
        e.frontmostPID = { 4242 }
        e.axTypeSleep = { _ in }
        e.typing = quietTyping()
        var value = ""
        e.typing.field = { _ in
            Executor.AXTextField(readValue: { value }, isSettable: { $0 == kAXSelectedTextAttribute }, set: { _, text in value += text; return true })
        }
        let inserted = e.execute(.type(text: "hello"), mapping: nil)
        #expect(inserted.via == "ax-insert" && inserted.observed["exact"] == "yes" && poster.log.isEmpty)
        e.typing.field = { _ in nil }
        #expect(e.execute(.type(text: "hello"), mapping: nil).via == "hid-events" && !poster.log.isEmpty)
    }

    @Test func typedKeysAreReadBackAndOnlyTheVerdictIsReported() {
        func exact(_ text: String, before: String?, after: String?) -> String? {
            let e = Executor(mode: .background, poster: RecordingPoster())
            e.preferAX = false
            e.frontmostPID = { 10 }
            e.axTypeSleep = { _ in }
            var (reads, t) = (0, 0.0)
            e.typing = TypingEnv(isSecureField: { _ in false }, focusedText: { _ in reads += 1; return reads == 1 ? before : after },
                                 now: { t += 0.05; return t })
            let out = e.execute(.type(text: text), mapping: nil)
            return out.ok ? out.observed["exact"] : "failed"
        }
        #expect(exact("teh ", before: "", after: "the ") == "no")  // autocorrect
        #expect(exact("it's \"fine\" - ok", before: "", after: "It\u{2019}s \u{201C}fine\u{201D} \u{2013} ok") == "yes")  // curly quotes, dash, case
        #expect(exact("hello", before: nil, after: nil) == "unknown")  // a field that cannot be read
    }

    @Test func aPressGivesTheShortTimeoutBackToTheElement() {
        var set: [Float] = []
        let node = AXNode(AXUIElementCreateSystemWide())
        _ = node.perform("AXPress") { set.append($1) }
        #expect(set == [AXNode.actionTimeout, AXNode.messagingTimeout])
    }
}
