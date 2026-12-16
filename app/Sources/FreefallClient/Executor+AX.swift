import ApplicationServices
import Foundation
import FreefallCore

extension Executor {
    /// What focusing a field needs, so the caret rule runs without a real field.
    struct FocusTarget {
        var setFocused: () -> Bool
        var valueLength: () -> Int?
        var setSelection: (CFRange) -> Bool

        init(setFocused: @escaping () -> Bool, valueLength: @escaping () -> Int?, setSelection: @escaping (CFRange) -> Bool) {
            self.setFocused = setFocused
            self.valueLength = valueLength
            self.setSelection = setSelection
        }

        init(_ node: AXNode) {
            setFocused = { node.set(kAXFocusedAttribute, kCFBooleanTrue) }
            valueLength = { node.isText && !node.isSecure ? node.value.map { ($0 as NSString).length } : nil }
            setSelection = { range in
                var r = range
                return AXValueCreate(.cfRange, &r).map { node.set(kAXSelectedTextRangeAttribute, $0) } ?? false
            }
        }
    }

    /// AppKit selects a field's whole text when it takes focus, so typing would replace it: park the caret at the end.
    static func focusAtEnd(_ f: FocusTarget) -> Bool {
        guard f.setFocused() else { return false }
        if let n = f.valueLength() { _ = f.setSelection(CFRange(location: n, length: 0)) }
        return true
    }

    /// The field typing goes to: the focused one, or a remembered one that still has the focus.
    static func typingField<N>(focused: N?, remembered: N?, isText: (N) -> Bool, hasFocus: (N) -> Bool) -> N? {
        if let f = focused, isText(f) { return f }
        if let r = remembered, isText(r), hasFocus(r) { return r }
        return nil
    }

    /// Performs an AX action. An answer that only came late may have landed, so it counts as sent (never redone as a click).
    static func pressed(_ n: AXNode, _ action: String) -> [String: String]? {
        let result = n.perform(action)
        guard result == .success || result == .cannotComplete else { return nil }
        return result == .success ? n.summary : n.summary.merging(["unconfirmed": "true"]) { a, _ in a }
    }

    /// Press a button-like element, or focus a text element.
    func axClick(_ hit: AXNode, planned: [OSEvent], cursor: CGPoint) -> ExecOutcome? {
        var node: AXNode? = hit
        for _ in 0..<4 {
            guard let n = node else { break }
            if n.isText {
                let t = clock.now()
                guard Self.focusAtEnd(FocusTarget(n)) else { return nil }
                lastFocused = n
                var obs = n.summary
                obs["focused"] = String(AXNode.application(pid: n.pid).focused.map { CFEqual($0.element, n.element) } ?? false)
                return ExecOutcome(ok: true, via: "ax-focus", postedAt: t, observed: obs, planned: planned, cursor: cursor)
            }
            if AXNode.pressRoles.contains(n.role), n.actions.contains(kAXPressAction) {
                let t = clock.now()
                guard let obs = Self.pressed(n, kAXPressAction) else { return nil }
                return ExecOutcome(ok: true, via: "ax-press", postedAt: t, observed: obs, planned: planned, cursor: cursor)
            }
            node = n.parent
        }
        return nil
    }

    /// Testable seam for `axType`: wraps the AX attributes of one focused text field.
    struct AXTextField {
        var isSecure: Bool
        var readValue: () -> String?
        var isSettable: (String) -> Bool
        var set: (String, String) -> Bool
        var summary: () -> [String: String]
        /// Walks the parents over IPC, so it runs only when step 2 needs it.
        var inWebArea: () -> Bool
        /// What `select` needs: the selected range and text, and a way to set the range.
        var selectedRange: () -> CFRange? = { nil }
        var selectedText: () -> String? = { nil }
        var setSelectedRange: (CFRange) -> Bool = { _ in false }

        init(_ node: AXNode) {
            isSecure = node.isSecure
            selectedRange = {
                guard let v = node.attr(kAXSelectedTextRangeAttribute), CFGetTypeID(v) == AXValueGetTypeID() else { return nil }
                var r = CFRange()
                return AXValueGetValue(v as! AXValue, .cfRange, &r) ? r : nil
            }
            selectedText = { node.string(kAXSelectedTextAttribute) }
            setSelectedRange = { range in
                var r = range
                return AXValueCreate(.cfRange, &r).map { node.set(kAXSelectedTextRangeAttribute, $0) } ?? false
            }
            inWebArea = { TypingPlan.isWeb(focused: node, pid: node.pid) }
            readValue = { node.value }
            isSettable = { node.isSettable($0) }
            set = { node.set($0, $1 as CFString) }
            summary = { node.summary }
        }

        init(isSecure: Bool = false, readValue: @escaping () -> String?, isSettable: @escaping (String) -> Bool,
             set: @escaping (String, String) -> Bool, summary: @escaping () -> [String: String] = { ["role": "AXTextArea"] },
             inWebArea: @escaping () -> Bool = { false }, selectedRange: @escaping () -> CFRange? = { nil },
             selectedText: @escaping () -> String? = { nil }, setSelectedRange: @escaping (CFRange) -> Bool = { _ in false })
        {
            self.selectedRange = selectedRange
            self.selectedText = selectedText
            self.setSelectedRange = setSelectedRange
            self.inWebArea = inWebArea
            self.isSecure = isSecure
            self.readValue = readValue
            self.isSettable = isSettable
            self.set = set
            self.summary = summary
        }
    }

    /// Quotes, dashes and the ellipsis an editor swaps in as you type, as plain characters.
    static let typographic = [("\u{2018}", "'"), ("\u{2019}", "'"), ("\u{201C}", "\""), ("\u{201D}", "\""),
                              ("\u{2013}", "-"), ("\u{2014}", "-"), ("\u{2026}", "...")]

    static func normalizeAXText(_ s: String) -> String {
        typographic.reduce(s) { $0.replacingOccurrences(of: $1.0, with: $1.1) }
            .replacingOccurrences(of: "\r\n", with: "\n")
            .replacingOccurrences(of: "\r", with: "\n")
            .replacingOccurrences(of: "\u{00A0}", with: " ")
            .lowercased()
    }

    static func occurrenceCount(of needle: String, in haystack: String) -> Int {
        guard !needle.isEmpty else { return 0 }
        var count = 0
        var start = haystack.startIndex
        while let range = haystack.range(of: needle, range: start..<haystack.endIndex) {
            count += 1
            start = range.upperBound
        }
        return count
    }

    /// True when `after` reflects inserting `text` into `before`, allowing
    /// editor normalization (e.g. Electron/Chromium `contenteditable` reporting
    /// `"\n"` when empty and `text + "\n"` after insert, or NBSP spaces).
    static func didAXInsert(_ text: String, before: String, after: String, requireCountIncrease: Bool) -> Bool {
        let normText = normalizeAXText(text)
        guard !normText.isEmpty else { return false }
        let normBefore = normalizeAXText(before)
        let normAfter = normalizeAXText(after)
        guard normAfter != normBefore, normAfter.contains(normText) else { return false }
        if requireCountIncrease && normBefore.contains(normText) {
            return occurrenceCount(of: normText, in: normAfter) > occurrenceCount(of: normText, in: normBefore)
        }
        return true
    }

    func waitForAXInsert(_ text: String, before: String, field: AXTextField, requireCountIncrease: Bool) -> String? {
        let stepUs: useconds_t = 10_000  // 10 ms
        let maxPolls = max(0, Int((axTypeSettleTimeout * 1000 / 10).rounded()))
        for attempt in 0...maxPolls {
            let after = field.readValue() ?? ""
            if Self.didAXInsert(text, before: before, after: after, requireCountIncrease: requireCountIncrease) {
                return after
            }
            if attempt < maxPolls { axTypeSleep(stepUs) }
        }
        return nil
    }

    /// Insert text into the focused text element of the app.
    func axType(_ text: String, app: AXNode, planned: [OSEvent]) -> ExecOutcome? {
        let remembered = lastFocused.flatMap { $0.pid == app.pid ? $0 : nil }
        guard let node = Self.typingField(focused: app.focused, remembered: remembered, isText: { $0.isText },
                                          hasFocus: { ($0.attr(kAXFocusedAttribute) as? Bool) == true }) else { return nil }
        return axType(text, field: AXTextField(node), planned: planned)
    }

    func axType(_ text: String, field: AXTextField, planned: [OSEvent]) -> ExecOutcome? {
        guard !text.isEmpty else { return nil }
        let before = field.readValue() ?? ""
        // 1) Replace the selection (inserts at the caret, like typing).
        if let out = axWrite(kAXSelectedTextAttribute, text, text: text, before: before, field: field, via: "ax-insert",
                             requireCountIncrease: false, planned: planned) { return out }
        return axSetValue(text, before: before, field: field, planned: planned)
    }

    /// One AX write. A late reply still counts when the text shows up, so it is never typed a second time.
    func axWrite(_ attribute: String, _ value: String, text: String, before: String, field: AXTextField, via: String,
                 requireCountIncrease: Bool, planned: [OSEvent]) -> ExecOutcome? {
        guard field.isSettable(attribute) else { return nil }
        let t = clock.now()
        let sent = field.set(attribute, value)
        if field.isSecure {
            return sent ? ExecOutcome(ok: true, via: via, postedAt: t, observed: field.summary(), planned: planned) : nil
        }
        guard let after = waitForAXInsert(text, before: before, field: field, requireCountIncrease: requireCountIncrease) else { return nil }
        var obs = field.summary()
        obs["value"] = after
        obs["exact"] = Exact.yes.rawValue
        return ExecOutcome(ok: true, via: via, postedAt: t, observed: obs, planned: planned)
    }

    /// Where `text` stands in `value`, case apart: the one place it does (`last`: the end of the field, blanks after it do not count); nil when it is
    /// nowhere, in two places, or (`last`) not at the end.
    static func selectionRange(of text: String, in value: String, last: Bool) -> CFRange? {
        let ns = value as NSString, options: NSString.CompareOptions = [.caseInsensitive]
        if last {
            let end = (value.trimmingCharacters(in: .whitespacesAndNewlines) as NSString).length
            let r = ns.range(of: text, options: options.union([.backwards, .anchored]), range: NSRange(location: 0, length: end))
            return r.location == NSNotFound ? nil : CFRange(location: r.location, length: r.length)
        }
        let first = ns.range(of: text, options: options)
        guard first.location != NSNotFound else { return nil }
        let rest = NSRange(location: first.location + 1, length: ns.length - first.location - 1)
        return ns.range(of: text, options: options, range: rest).location == NSNotFound ? CFRange(location: first.location, length: first.length) : nil
    }

    /// `select "text"`: the text is taken as the selection of the focused field, so the next `type` replaces it. It counts only when the field then
    /// reports exactly that text selected: an editor that ignores the range (Chromium) keeps its own and the step fails, the old selection put back.
    func selectText(_ text: String, last: Bool, field: AXTextField) -> ExecOutcome {
        func fail(_ why: String) -> ExecOutcome { ExecOutcome(ok: false, error: "select_failed: \(why)", via: "none") }
        guard !field.isSecure, field.isSettable(kAXSelectedTextRangeAttribute), let value = field.readValue() else { return fail("this field cannot be selected in") }
        guard let range = Self.selectionRange(of: text, in: value, last: last) else {
            return fail(last ? "the field no longer ends with it" : "it is not in the field exactly once")
        }
        let before = field.selectedRange(), t = clock.now()
        let want = (value as NSString).substring(with: NSRange(location: range.location, length: range.length))
        let maxPolls = max(0, Int((axTypeSettleTimeout * 1000 / 10).rounded()))
        _ = field.setSelectedRange(range)
        for attempt in 0...maxPolls {
            if field.selectedText() == want { return ExecOutcome(ok: true, via: "ax-select", postedAt: t, observed: field.summary().filter { $0.key != "value" }) }
            if attempt < maxPolls { axTypeSleep(10_000) }
        }
        if let before { _ = field.setSelectedRange(before) }
        return fail("the app ignored the selection")
    }

    /// `select` in the app typing goes to: nothing is selected in dry-run, and in drive only where the keys would land.
    func selectInFocus(_ text: String, last: Bool) -> ExecOutcome {
        if mode == .dryRun { return ExecOutcome(ok: true, via: "dry-run", postedAt: clock.now()) }
        if mode == .drive, let why = driveKeyRefusal() { return ExecOutcome(ok: false, error: why, via: "none") }
        guard let pid = targetPID(at: nil), let field = typing.field(pid) else { return ExecOutcome(ok: false, error: "select_failed: no text field has the focus", via: "none") }
        return selectText(text, last: last, field: field)
    }

    /// AX before events: a left click presses or focuses, `type` inserts, Return and Escape confirm and cancel.
    func axFirst(_ cmd: Command, app: AXNode, planned: [OSEvent], cursor: CGPoint?) -> ExecOutcome? {
        switch cmd {
        case .click(_, _, let button, let count) where button == .left && count == 1:
            guard let p = cursor, let hit = app.elementOrDeepest(at: p) else { return nil }
            return axClick(hit, planned: planned, cursor: p)
        case .type(let text):
            return axType(text, app: app, planned: planned)
        case .press(let keys) where keys.count == 1:
            return axPress(keys[0], app: app, planned: planned)
        default:
            return nil
        }
    }

    /// Return confirms and Escape cancels the focused element when it supports it.
    func axPress(_ key: String, app: AXNode, planned: [OSEvent]) -> ExecOutcome? {
        guard let f = app.focused else { return nil }
        let action: String
        switch key {
        case "return": action = kAXConfirmAction
        case "escape": action = kAXCancelAction
        default: return nil
        }
        guard f.actions.contains(action) else { return nil }
        let t = clock.now()
        guard let obs = Self.pressed(f, action) else { return nil }
        return ExecOutcome(ok: true, via: "ax-confirm", postedAt: t, observed: obs, planned: planned)
    }
}
