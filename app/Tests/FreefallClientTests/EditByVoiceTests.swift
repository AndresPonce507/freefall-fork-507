import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// `select` picks text in the focused field and the next `type` replaces it. Offline: a fake field, nothing is posted or focused.
@Suite struct EditByVoiceTests {
    /// A text field in memory. `honors: false` is an editor that ignores a range it is given (Chromium).
    final class Field {
        var value: String
        var range = CFRange(location: 0, length: 0)
        var honors = true
        init(_ value: String) { self.value = value }

        var selected: String { (value as NSString).substring(with: NSRange(location: range.location, length: range.length)) }

        func ax(secure: Bool = false) -> Executor.AXTextField {
            Executor.AXTextField(
                isSecure: secure, readValue: { self.value }, isSettable: { _ in true },
                set: { attribute, text in
                    guard attribute == kAXSelectedTextAttribute else { return false }
                    self.value = (self.value as NSString).replacingCharacters(in: NSRange(location: self.range.location, length: self.range.length), with: text)
                    self.range = CFRange(location: self.range.location + (text as NSString).length, length: 0)
                    return true
                },
                selectedRange: { self.range }, selectedText: { self.selected },
                setSelectedRange: { r in if self.honors { self.range = r }; return true })
        }
    }

    func executor(_ field: Field, secure: Bool = false) -> Executor {
        let e = Executor(mode: .drive, poster: RecordingPoster())
        e.frontmostPID = { 4242 }
        e.axTypeSleep = { _ in }
        e.typing = TypingEnv(isSecureField: { _ in secure }, focusedText: { _ in nil })
        e.typing.field = { _ in field.ax(secure: secure) }
        return e
    }

    @Test func changeSwapsTheWordInPlaceAndTheFieldKeepsTheRest() {
        let field = Field("see you Tuesday at 5, Tuesday is bad")
        let e = executor(field)
        #expect(!e.execute(.selectText(text: "Tuesday", last: false), mapping: nil).ok)  // two places: it will not guess
        field.value = "see you Tuesday at 5"
        let picked = e.execute(.selectText(text: "tuesday", last: false), mapping: nil)
        #expect(picked.ok && picked.via == "ax-select" && picked.observed["value"] == nil)
        #expect(e.execute(.type(text: "Wednesday"), mapping: nil).via == "ax-insert")
        #expect(field.value == "see you Wednesday at 5")
    }

    @Test func aFieldThatIgnoresTheRangeFailsAndKeepsItsOwnSelection() {
        let field = Field("see you Tuesday")
        field.range = CFRange(location: 4, length: 3)
        field.honors = false
        let out = executor(field).execute(.selectText(text: "Tuesday", last: false), mapping: nil)
        #expect(!out.ok && out.error?.hasPrefix("select_failed") == true)
        #expect(field.range.location == 4 && field.range.length == 3 && field.value == "see you Tuesday")
        #expect(executor(Field("hunter2"), secure: true).execute(.selectText(text: "hunter2", last: false), mapping: nil).error?.hasPrefix("select_failed") == true)  // a secret field is never read
    }

    @Test func lastTakesThePieceOnlyWhileTheFieldStillEndsWithIt() {
        let field = Field("hi Ana. see you Thursday \n")
        let e = executor(field)
        let took = e.execute(.selectText(text: "See you Thursday", last: true), mapping: nil)
        #expect(took.ok && field.selected == "see you Thursday")
        field.value = "hi Ana. see you Thursday, thanks"  // he typed on
        #expect(e.execute(.selectText(text: "see you Thursday", last: true), mapping: nil).error == "select_failed: the field no longer ends with it")
        e.mode = .dryRun
        #expect(e.execute(.selectText(text: "x", last: true), mapping: nil).via == "dry-run")  // dry-run selects nothing
    }
}
