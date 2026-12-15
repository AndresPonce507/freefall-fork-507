import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

final class FakeClipboard: Clipboard {
    var items: [[String: Data]]
    var writes = 0
    var changeCount = 0
    init(_ items: [[String: Data]]) { self.items = items }
    var text: String? { items.first?["public.utf8-plain-text"].flatMap { String(data: $0, encoding: .utf8) } }
    func snapshot() -> ClipboardSnapshot { ClipboardSnapshot(items: items) }
    func setText(_ text: String) -> Bool {
        writes += 1
        changeCount += 1
        items = [["public.utf8-plain-text": Data(text.utf8)]]
        return true
    }
    func restore(_ saved: ClipboardSnapshot) { items = saved.items; changeCount += 1 }
}

/// Notes what is on the board when the "v" of cmd+v goes out.
final class PasteSpy: EventPoster {
    let board: FakeClipboard
    var log: [OSEvent] = []
    var boardAtPaste: String?
    var failAt: Int?
    var onPasteKey: (() -> Void)?
    init(_ board: FakeClipboard) { self.board = board }
    func post(_ e: OSEvent, to target: PostTarget) throws {
        if e.kind == .keyDown, e.key == "v" { boardAtPaste = board.text; onPasteKey?() }
        if let n = failAt, log.count == n { throw PostError.createFailed("spy") }
        log.append(e)
    }
}

@Suite struct WebTypingTests {
    let original: [[String: Data]] = [
        ["public.utf8-plain-text": Data("my own copy".utf8), "public.png": Data([1, 2, 3])],
        ["public.file-url": Data("file:///tmp/a.txt".utf8)],
    ]

    func driveExecutor(_ board: FakeClipboard, web: Bool, bundle: String? = nil) -> (Executor, PasteSpy) {
        let spy = PasteSpy(board)
        let ex = Executor(mode: .drive, poster: spy)
        ex.frontmostPID = { 4242 }
        ex.axTypeSleep = { _ in }
        ex.typing = TypingEnv(clipboard: board, isWebEditor: { _ in web }, bundleID: { _ in bundle },
                              isSecureField: { _ in false }, focusedText: { _ in spy.boardAtPaste ?? "" })
        return (ex, spy)
    }

    @Test func longTextIntoAWebEditorIsPastedAndTheClipboardComesBack() {
        let long = String(repeating: "lorem ipsum ", count: 30)
        let board = FakeClipboard(original)
        let (ex, spy) = driveExecutor(board, web: true)
        #expect(ex.execute(.type(text: long), mapping: nil).ok)
        #expect(spy.boardAtPaste == long)
        #expect(spy.log.filter { $0.kind == .unicode }.isEmpty)
        #expect(spy.log.filter { $0.kind == .keyDown }.map(\.key) == ["cmd", "v"])
        #expect(board.items == original)
    }

    @Test func shortTextKeepsTyping() {
        let board = FakeClipboard(original)
        let (ex, spy) = driveExecutor(board, web: true)
        #expect(ex.execute(.type(text: "hello"), mapping: nil).ok)
        #expect(spy.log.map(\.text) == ["hello"] && board.writes == 0)
    }

    @Test func webAreaNeverFallsBackToSettingAXValue() {
        let ex = Executor(mode: .background, poster: RecordingPoster())
        var sets: [String] = []
        let field = Executor.AXTextField(
            readValue: { "" }, isSettable: { $0 == kAXValueAttribute },
            set: { attr, _ in sets.append(attr); return true }, inWebArea: { true })
        #expect(ex.axType("hello", field: field, planned: []) == nil)
        #expect(sets.isEmpty)
    }

    @Test func chatNewlinesAreShiftReturn() {
        let board = FakeClipboard(original)
        let (ex, spy) = driveExecutor(board, web: false, bundle: "com.tinyspeck.slackmacgap")
        #expect(ex.execute(.type(text: "line one\nline two"), mapping: nil).ok)
        #expect(spy.log.map(\.describe) == [
            "unicode(\"line one\")", "key_down(shift=0x38) flags=0x20000", "key_down(return=0x24) flags=0x20000",
            "key_up(return=0x24) flags=0x20000", "key_up(shift=0x38)", "unicode(\"line two\")",
        ])
    }

    @Test func longTextIntoAPasswordFieldIsNeverPasted() {
        let board = FakeClipboard(original)
        let (ex, spy) = driveExecutor(board, web: true)
        ex.typing.isSecureField = { _ in true }
        #expect(ex.execute(.type(text: String(repeating: "s", count: 300)), mapping: nil).ok)
        #expect(board.writes == 0 && spy.boardAtPaste == nil)
    }

    @Test func aCopyHeMakesDuringThePasteIsKept() {
        let board = FakeClipboard(original)
        let (ex, spy) = driveExecutor(board, web: true)
        spy.onPasteKey = { board.items = [["public.utf8-plain-text": Data("his new copy".utf8)]]; board.changeCount += 1 }
        #expect(ex.execute(.type(text: String(repeating: "lorem ", count: 50)), mapping: nil).ok)
        #expect(board.text == "his new copy")
    }

    @Test func theClipboardStaysUntilTheSlowPageShowsTheText() {
        let long = String(repeating: "lorem ipsum ", count: 30)
        let board = FakeClipboard(original)
        let (ex, spy) = driveExecutor(board, web: true)
        var boardAtReads: [String?] = []
        ex.typing.focusedText = { _ in boardAtReads.append(board.text); return boardAtReads.count > 40 ? spy.boardAtPaste : "" }
        #expect(ex.execute(.type(text: long), mapping: nil).ok && boardAtReads.count > 40 && boardAtReads.allSatisfy { $0 == long } && board.items == original)
    }

    @Test func aPageThatBlocksThePasteFailsAndTheClipboardComesBack() {
        let board = FakeClipboard(original)
        let (ex, _) = driveExecutor(board, web: true)
        var (reads, t) = (0, 0.0)
        ex.typing.now = { t += 1; return t }  // a hung page: 1 s per look
        ex.typing.focusedText = { _ in reads += 1; return "" }
        let out = ex.execute(.type(text: String(repeating: "lorem ", count: 50)), mapping: nil)
        #expect(!out.ok && out.error != nil && board.items == original && reads < 5)
    }

    @Test func aPasteTheFieldCannotShowIsNotReportedFailed() {
        for (before, after) in [(nil, ""), ("", nil), ("", "\u{1F642} reshaped")] as [(String?, String?)] {
            let board = FakeClipboard(original)
            let (ex, _) = driveExecutor(board, web: true)
            var reads = 0
            ex.typing.focusedText = { _ in reads += 1; return reads == 1 ? before : after }
            #expect(ex.execute(.type(text: String(repeating: "lorem ", count: 50)), mapping: nil).ok && board.items == original)
        }
    }

    @Test func aChatCrLfIsOneShiftReturn() {
        let (ex, spy) = driveExecutor(FakeClipboard(original), web: false, bundle: "com.tinyspeck.slackmacgap")
        #expect(ex.execute(.type(text: "a\r\nb"), mapping: nil).ok && spy.log.filter { $0.kind == .keyDown && $0.key == "return" }.count == 1)
    }

    @Test func theWebAreaWalkRunsOnlyWhenTheFirstStepFailed() {
        let ex = Executor(mode: .background, poster: RecordingPoster())
        var walks = 0
        func field(settable: String) -> Executor.AXTextField {
            var value = ""
            return Executor.AXTextField(readValue: { value }, isSettable: { $0 == settable },
                                        set: { _, text in value = text; return true }, inWebArea: { walks += 1; return false })
        }
        #expect(ex.axType("hi", field: field(settable: kAXSelectedTextAttribute), planned: [])?.via == "ax-insert" && walks == 0)
        #expect(ex.axType("hi", field: field(settable: kAXValueAttribute), planned: [])?.via == "ax-value" && walks == 1)
    }
}
