import AppKit
import FreefallCore

/// Everything the typing path touches outside the executor, so tests swap it out.
struct TypingEnv {
    var clipboard: Clipboard = SystemClipboard()
    var isWebEditor: (pid_t) -> Bool = { TypingPlan.isWeb(focused: AXNode.application(pid: $0).focused, pid: $0) }
    var bundleID: (pid_t) -> String? = { NSRunningApplication(processIdentifier: $0)?.bundleIdentifier }
    /// No answer from the focus counts as secure: a secret must never reach the clipboard.
    var isSecureField: (pid_t) -> Bool = { AXNode.application(pid: $0).focused?.isSecure ?? true }
    /// What the focused field holds now. Apps read the clipboard a beat after cmd+v, so his copy goes back only once it shows the text.
    var focusedText: (pid_t) -> String? = { AXNode.application(pid: $0).focused?.value }
    var now: () -> Double = { Double(DispatchTime.now().uptimeNanoseconds) / 1e9 }
    /// The focused text field, to type through it.
    var field: (pid_t) -> Executor.AXTextField? = { AXNode.application(pid: $0).focused.flatMap { $0.isText ? Executor.AXTextField($0) : nil } }
}

struct ClipboardSnapshot: Equatable { var items: [[String: Data]] }

protocol Clipboard {
    var changeCount: Int { get }
    func snapshot() -> ClipboardSnapshot
    func setText(_ text: String) -> Bool
    func restore(_ saved: ClipboardSnapshot)
}

/// The general pasteboard: every item with every type it holds.
struct SystemClipboard: Clipboard {
    var board: NSPasteboard { .general }
    var changeCount: Int { board.changeCount }

    func snapshot() -> ClipboardSnapshot {
        ClipboardSnapshot(items: (board.pasteboardItems ?? []).map { item in
            Dictionary(item.types.compactMap { t in item.data(forType: t).map { (t.rawValue, $0) } }, uniquingKeysWith: { a, _ in a })
        })
    }

    func setText(_ text: String) -> Bool {
        board.clearContents()
        let item = NSPasteboardItem()
        item.setString(text, forType: .string)
        // nspasteboard.org markers: clipboard managers skip an item that carries them.
        for marker in ["org.nspasteboard.TransientType", "org.nspasteboard.ConcealedType"] {
            item.setData(Data(), forType: NSPasteboard.PasteboardType(marker))
        }
        return board.writeObjects([item])
    }

    func restore(_ saved: ClipboardSnapshot) {
        board.clearContents()
        let items = saved.items.map { types -> NSPasteboardItem in
            let item = NSPasteboardItem()
            for (type, data) in types { item.setData(data, forType: NSPasteboard.PasteboardType(type)) }
            return item
        }
        if !items.isEmpty { board.writeObjects(items) }
    }
}

enum PasteError: Error, CustomStringConvertible {
    case notLanded
    var description: String { "paste_not_seen: the field did not change after cmd+v; look before typing it again (some editors hide their text)" }
}

enum TypingPlan {
    /// About ten typed chunks. Above it a web editor can drop or mangle keys, so the text is pasted;
    /// below it typing is quick and leaves his clipboard alone.
    static let pasteOver = 200
    /// 10 ms polls, and a clock cap too (each poll is two AX calls): a busy page gets 1.5 s to read the clipboard.
    static let landPolls = 150
    static let landSeconds = 1.5
    /// Typed keys get the same look, shorter: the field either shows the text at once or an app rewrote it.
    static let exactPolls = 30
    static let exactSeconds = 0.3
    static let chatApps: Set<String> = ["com.tinyspeck.slackmacgap", "net.whatsapp.WhatsApp", "com.apple.MobileSMS", "com.hnc.Discord",
                                      "com.anthropic.claudefordesktop", "com.openai.chat"]
    static let webApps = WebAccessibility.chromiumBrowsers.union(["com.tinyspeck.slackmacgap", "com.hnc.Discord"])

    /// A known Chromium or Electron app, or a focus that sits inside an AXWebArea.
    static func isWeb(focused node: AXNode?, pid: pid_t) -> Bool {
        if let id = NSRunningApplication(processIdentifier: pid)?.bundleIdentifier, webApps.contains(id) { return true }
        var n = node
        for _ in 0..<40 {
            guard let cur = n else { return false }
            if cur.role == "AXWebArea" { return true }
            n = cur.parent
        }
        return false
    }
}

extension Executor {
    /// Posts a command's events; `type` text may instead be pasted (long, web) or get shift+return newlines (chat apps).
    /// A `type` also answers whether its field then held the text.
    func postTyped(_ cmd: Command, _ planned: [OSEvent], to target: PostTarget) throws -> Exact? {
        let pid: pid_t?
        if case .process(let p) = target { pid = p } else { pid = frontmostPID() }
        guard case .type(let text) = cmd, let pid else {
            try postAll(planned, to: target)
            return nil
        }
        let secure = typing.isSecureField(pid)
        if text.count > TypingPlan.pasteOver, !secure, typing.isWebEditor(pid), let exact = try pasted(text, pid: pid, to: target) { return exact }
        let before = secure ? nil : typing.focusedText(pid)
        if text.contains(where: \.isNewline), TypingPlan.chatApps.contains(typing.bundleID(pid) ?? "") {
            var h = held
            try postAll(EventPlanner.planChatType(text, held: &h), to: target)
        } else {
            try postAll(planned, to: target)
        }
        return typedExact(text, before: before, pid: pid)
    }

    /// Reads the focused field until it shows `text` as inserted into `before` (the last read, and whether it did): at most `polls` reads and `seconds`.
    func landing(_ text: String, before: String?, pid: pid_t, polls: Int, seconds: Double) -> (after: String?, landed: Bool) {
        let deadline = typing.now() + seconds
        var after: String?
        for poll in 0...polls {
            after = typing.focusedText(pid)
            if let b = before, let a = after, Self.didAXInsert(text, before: b, after: a, requireCountIncrease: true) { return (after, true) }
            if poll == polls || typing.now() >= deadline { break }
            axTypeSleep(10_000)
        }
        return (after, false)
    }

    /// Typed keys, read back: yes when the field shows the text, no when it changed but does not (autocorrect, a swapped word), unknown
    /// when it cannot be read, did not change, or the text has line breaks (a chat editor may store them another way).
    func typedExact(_ text: String, before: String?, pid: pid_t) -> Exact {
        let needle = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let before, !needle.isEmpty, !needle.contains(where: \.isNewline) else { return .unknown }
        let (after, landed) = landing(needle, before: before, pid: pid, polls: TypingPlan.exactPolls, seconds: TypingPlan.exactSeconds)
        if landed { return .yes }
        guard let after, Self.normalizeAXText(after) != Self.normalizeAXText(before) else { return .unknown }
        return .no
    }

    /// The whole text through cmd+v. His clipboard is put back on every exit, a failed post included, and only
    /// once the field shows the text. It throws only when the field was readable and never changed: anything
    /// else may hold the text, and a retry would paste it twice. Nil when the clipboard would not take the
    /// text, so the caller types it instead; else whether the field then held it.
    func pasted(_ text: String, pid: pid_t, to target: PostTarget) throws -> Exact? {
        let board = typing.clipboard
        let saved = board.snapshot()
        guard board.setText(text) else {
            board.restore(saved)
            return nil
        }
        let ours = board.changeCount
        defer {
            if board.changeCount == ours { board.restore(saved) }  // he copied meanwhile: keep his
        }
        let before = typing.focusedText(pid)
        var h = held
        try postAll(EventPlanner.plan(.press(keys: ["cmd", "v"]), mapping: nil, held: &h), to: target)
        let (after, landed) = landing(text, before: before, pid: pid, polls: TypingPlan.landPolls, seconds: TypingPlan.landSeconds)
        if landed { return .yes }
        if let b = before, let a = after, Self.normalizeAXText(a) == Self.normalizeAXText(b) { throw PasteError.notLanded }
        return before != nil && after != nil ? .no : .unknown
    }

    /// Step 2 of `axType`. A web editor never sees a set value (Send would send the old text): it types or pastes instead.
    func axSetValue(_ text: String, before: String, field: AXTextField, planned: [OSEvent]) -> ExecOutcome? {
        guard !field.inWebArea() else { return nil }
        // Empty Chromium/Electron `contenteditable` fields report `"\n"` as their empty-block sentinel; drop it so
        // we do not prepend a stray leading newline/space before the dictated text.
        let nextValue = (before == "\n" || before == "\r\n") && !text.hasPrefix("\n") ? text : before + text
        return axWrite(kAXValueAttribute, nextValue, text: text, before: before, field: field, via: "ax-value",
                       requireCountIncrease: true, planned: planned)
    }
}
