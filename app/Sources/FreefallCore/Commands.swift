import Foundation

/// Line-command grammar, mirror of `freefall/commands.py`.
///
///     move X Y            click X Y [left|right|middle] [xN]     double X Y
///     drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
///     press KEY[+KEY]     hold KEY | release KEY                  wait MS
///     hold mouse [left|right|middle] | release mouse
///     inspect X Y W H     say "short spoken reply"                done "summary"
///     task add "..." | task activate ID | task done ID | note "..."
///     press #N | click #N    type #N "text"    focus #N   (element N of the
///                                                         ax.elements table)
///     open "Safari" | open "Downloads"   (open an app or a folder, see OpenTarget)
///     find file "invoice" | menu "File > Export as PDF…"   (a home-folder search; a menu item by its path)
///     readback                                           (the draft in his field is spoken here; changes nothing)
///     point X Y ["label"] | point #N ["label"]           (show, never act)
///     circle X Y R    arrow X1 Y1 X2 Y2    highlight X Y W H    clear
///                                                         (overlay ink; `ink `
///                                                          prefix accepted)
///
/// Lenient like the Python parser: bullets, numbering, backticks, commas,
/// `click(10, 20)` and smart quotes are accepted; prose returns nil.
public enum MouseButton: String, Codable, Sendable { case left, right, middle }

public enum Command: Equatable, Sendable {
    case move(x: Int, y: Int)
    case click(x: Int, y: Int, button: MouseButton, count: Int)
    case double(x: Int, y: Int)
    case drag(x1: Int, y1: Int, x2: Int, y2: Int)
    case scroll(x: Int, y: Int, dx: Int, dy: Int)
    case type(text: String)
    case press(keys: [String])
    case hold(key: String)
    case release(key: String)  // "all" releases everything
    case holdMouse(button: MouseButton)
    case releaseMouse
    case wait(ms: Int)
    case inspect(x: Int, y: Int, w: Int, h: Int)
    case say(text: String)
    case done(text: String)
    case note(text: String)
    case taskAdd(text: String)
    case taskActivate(id: Int)
    case taskDone(id: Int)
    /// Act on element `n` of the table named in the wire command (no coordinates).
    case pressElement(n: Int)
    case typeElement(n: Int, text: String)
    case focusElement(n: Int)
    /// Open (or bring forward) an app, or open a folder, by name. No OS events,
    /// but it acts: refused in Guide.
    case open(target: String)
    /// `find file "name"`: a Spotlight search of the home folder, answered with paths. Reads only.
    case findFile(name: String)
    /// `menu "File > Export as PDF…"`: press a menu item by its path.
    case menuRun(spec: String)
    /// `select "text"` / `select last "text"`: pick that text in the focused field; only a single match, or only the end of the field when `last`. Moves no input.
    case selectText(text: String, last: Bool)
    /// `readback`: the focused field's draft is spoken on this Mac. Reads only; its text goes to no engine.
    case readBack
    /// Guide: fly the pointer overlay to a place and show a label. Never acts.
    case pointAt(x: Int, y: Int, label: String)
    case pointElement(n: Int, label: String)
    /// Overlay ink. Never acts.
    case circle(x: Int, y: Int, r: Int)
    case arrow(x1: Int, y1: Int, x2: Int, y2: Int)
    case highlight(x: Int, y: Int, w: Int, h: Int)
    case clearInk

    /// The element id for element commands.
    public var element: Int? {
        switch self {
        case .pressElement(let n), .typeElement(let n, _), .focusElement(let n), .pointElement(let n, _): return n
        default: return nil
        }
    }

    /// What Guide mode lets through: speech, notes, waits, a look, points and
    /// ink. Everything else would post input or change the app and is refused
    /// there. A case added later is refused until it is listed here.
    public var isGuideSafe: Bool {
        switch self {
        case .say, .done, .note, .taskAdd, .taskActivate, .taskDone, .wait, .inspect,
             .pointAt, .pointElement, .circle, .arrow, .highlight, .clearInk:
            return true
        default:
            return false
        }
    }

    /// Point and ink lines: drawn on the overlay, nothing else.
    public var isShow: Bool {
        switch self {
        case .pointAt, .pointElement, .circle, .arrow, .highlight, .clearInk: return true
        default: return false
        }
    }

    public var verb: String {
        switch self {
        case .move: return "move"
        case .click: return "click"
        case .double: return "double"
        case .drag: return "drag"
        case .scroll: return "scroll"
        case .type: return "type"
        case .press: return "press"
        case .hold, .holdMouse: return "hold"
        case .release, .releaseMouse: return "release"
        case .wait: return "wait"
        case .inspect: return "inspect"
        case .say: return "say"
        case .done: return "done"
        case .note: return "note"
        case .taskAdd, .taskActivate, .taskDone: return "task"
        case .pressElement: return "press"
        case .typeElement: return "type"
        case .focusElement: return "focus"
        case .open: return "open"
        case .findFile: return "find"
        case .menuRun: return "menu"
        case .selectText: return "select"
        case .readBack: return "readback"
        case .pointAt, .pointElement: return "point"
        case .circle: return "circle"
        case .arrow: return "arrow"
        case .highlight: return "highlight"
        case .clearInk: return "clear"
        }
    }

    /// Commands that change the outside world.
    public var isMutating: Bool { ["click", "double", "drag", "type", "press", "hold", "scroll", "focus", "open", "menu"].contains(verb) }

    /// The screenshot point a pointer command acts on (first point for drag).
    public var point: (x: Int, y: Int)? {
        switch self {
        case .move(let x, let y), .click(let x, let y, _, _), .double(let x, let y), .scroll(let x, let y, _, _):
            return (x, y)
        case .drag(let x1, let y1, _, _): return (x1, y1)
        case .inspect(let x, let y, let w, let h): return (x + w / 2, y + h / 2)
        case .pointAt(let x, let y, _): return (x, y)
        default: return nil
        }
    }
}

public struct ParsedLine: Equatable, Sendable {
    public var raw: String
    public var index: Int
    public var result: Result
    public enum Result: Equatable, Sendable {
        case command(Command)
        case rejected(String)
    }
    public var command: Command? { if case .command(let c) = result { return c }; return nil }
}

public enum CommandParser {
    typealias Reader = (Line) -> ParsedLine?

    public static let maxWaitMs = 10_000
    public static let maxTypeChars = 2_000
    static let inkVerbs: Set<String> = ["circle", "arrow", "highlight", "clear"]
    public static let maxElementID = 100_000
    public static let maxOpenChars = 200
    public static let maxLabelChars = 120
    static let verbAliases: [String: String] = [
        "doubleclick": "double", "double_click": "double", "dblclick": "double",
        "rightclick": "click", "right_click": "click", "mouse_move": "move", "hover": "move",
        "key": "press", "hotkey": "press", "keypress": "press", "sleep": "wait",
        "finish": "done", "write": "type",
    ]
    /// What Python's str.strip() trims. Foundation's .whitespaces adds U+200B and misses \v \f \u{1C}-\u{1F} \u{85} \u{2028} \u{2029}.
    static let space = CharacterSet(charactersIn: "\t\n\u{0B}\u{0C}\r\u{1C}\u{1D}\u{1E}\u{1F} \u{85}\u{A0}\u{1680}\u{2028}\u{2029}\u{202F}\u{205F}\u{3000}")
        .union(CharacterSet(charactersIn: "\u{2000}"..."\u{200A}"))
    static let rightClicks: Set<String> = ["rightclick", "right_click"]

    /// One reader per verb. A new verb is one line here and its function; `verbs` follows.
    static let readers: [String: Reader] = [
        "move": readMove, "double": readMove, "click": readClick, "drag": readDrag, "scroll": readScroll,
        "inspect": readInspect, "press": readPress, "focus": element, "hold": readHold, "release": readHold,
        "wait": readWait, "task": readTask, "point": readPoint, "ink": readInk,
        "circle": readShape, "arrow": readShape, "highlight": readShape, "clear": readClear, "readback": readReadBack,
        "type": readType, "find": readReach, "menu": readReach, "select": readReach,
        "say": text { .say(text: $0) }, "done": text { .done(text: $0) }, "note": text { .note(text: $0) },
        "open": text({ .open(target: $0) }, problem: openProblem),
    ]
    static let verbs = Set(readers.keys)

    static func unquote(_ text: String) -> String {
        let s = text.trimmingCharacters(in: CommandParser.space)
        guard isQuoted(s) else { return s }
        let inner = Array(s.unicodeScalars.dropFirst().dropLast())
        var out = String.UnicodeScalarView()
        var i = 0
        while i < inner.count {
            let ch = inner[i]
            if ch == "\\", i + 1 < inner.count {
                let n = inner[i + 1]
                switch n {
                case "n": out.append("\n")
                case "t": out.append("\t")
                case "\"", "'", "\\": out.append(n)
                default: out.append("\\"); out.append(n)
                }
                i += 2
                continue
            }
            out.append(ch)
            i += 1
        }
        return String(out)
    }

    static func clean(_ line: String) -> String {
        var s = line
        for (a, b) in [("“", "\""), ("”", "\""), ("„", "\""), ("‘", "'"), ("’", "'")] {
            s = s.replacingOccurrences(of: a, with: b)
        }
        s = s.trimmingCharacters(in: CommandParser.space)
        // strip one prefix: bullets, "1." / "1)", or backticks
        if let r = s.range(of: #"^(?:[-*•>]+\s*|\d+[.)]\s+|`+)"#, options: .regularExpression) {
            s.removeSubrange(r)
        }
        while s.hasSuffix("`") { s.removeLast() }
        s = s.trimmingCharacters(in: CommandParser.space)
        // click(10, 20) -> click 10, 20
        if let r = s.range(of: #"^([A-Za-z_]+)\((.*)\)\s*;?$"#, options: .regularExpression), r == s.startIndex..<s.endIndex,
            let open = s.firstIndex(of: "("), let close = s.lastIndex(of: ")")
        {
            s = String(s[..<open]) + " " + String(s[s.index(after: open)..<close])
        }
        return s
    }

    static func isNumber(_ t: String) -> Bool {
        t.range(of: #"^-?\d+(?:\.\d+)?$"#, options: .regularExpression) != nil
    }

    static func leadsWithNumber(_ tokens: [String]) -> Bool {
        tokens.first.map { $0.range(of: #"^-?\d"#, options: .regularExpression) != nil } ?? false
    }

    static func isQuoted(_ t: String) -> Bool {
        let u = t.unicodeScalars
        guard u.count >= 2, let f = u.first, f == "\"" || f == "'" else { return false }
        return u.last == f
    }

    /// True when `text` opens a quote that never closes (a cut-off line), like the engine's `_unterminated_quote`.
    static func unterminatedQuote(_ text: String) -> Bool {
        let s = Array(text.trimmingCharacters(in: space).unicodeScalars)
        guard let q = s.first, q == "\"" || q == "'" else { return false }
        var i = 1
        while i < s.count {
            if s[i] == "\\" { i += 2; continue }
            if s[i] == q { return false }
            i += 1
        }
        return true
    }

    static func nums(_ tokens: [String], _ n: Int) -> [Int]? {
        guard tokens.count >= n else { return nil }
        var out: [Int] = []
        for t in tokens.prefix(n) {
            guard isNumber(t), let d = Double(t),
                  d >= Double(Int32.min), d <= Double(Int32.max) else { return nil }
            out.append(Int(d.rounded(.toNearestOrEven)))
        }
        return out
    }

    /// Parse one line. nil for blank lines, comments and prose.
    public static func parse(_ line: String, width: Int? = nil, height: Int? = nil, index: Int = 0) -> ParsedLine? {
        let s = clean(line)
        if s.isEmpty || s.hasPrefix("#") || s.hasPrefix("//") { return nil }
        guard let vr = s.range(of: #"^[A-Za-z_]+"#, options: .regularExpression) else { return nil }
        // \b after verb: next char must not be a word char
        if let next = s[vr.upperBound...].first, next.isNumber { return nil }
        let word = String(s[vr])
        let verb = verbAliases[word.lowercased()] ?? word.lowercased()
        guard let read = readers[verb] else { return nil }
        let rest = String(s[vr.upperBound...]).trimmingCharacters(in: CommandParser.space)
        return read(Line(verb: verb, word: word, rest: rest, raw: s, index: index, width: width, height: height))
    }
}

/// Feed streamed text; get complete, validated lines back immediately.
public struct LineParser {
    public var width: Int?
    public var height: Int?
    public private(set) var buffer = ""
    public private(set) var count = 0
    public private(set) var prose: [String] = []
    var inFence = false

    public init(width: Int? = nil, height: Int? = nil) {
        self.width = width
        self.height = height
    }

    public mutating func feed(_ chunk: String) -> [ParsedLine] {
        buffer += chunk
        var out: [ParsedLine] = []
        while let nl = buffer.firstIndex(of: "\n") {
            let line = String(buffer[..<nl])
            buffer = String(buffer[buffer.index(after: nl)...])
            out += handle(line)
        }
        return out
    }

    public mutating func flush() -> [ParsedLine] {
        let line = buffer
        buffer = ""
        return line.trimmingCharacters(in: CommandParser.space).isEmpty ? [] : handle(line)
    }

    mutating func handle(_ rawLine: String) -> [ParsedLine] {
        var line = rawLine
        let stripped = line.trimmingCharacters(in: CommandParser.space)
        if stripped.hasPrefix("```") {
            inFence.toggle()
            let rest = String(stripped.drop(while: { $0 == "`" })).trimmingCharacters(in: CommandParser.space)
            let isTag = rest.range(of: #"^[A-Za-z0-9_-]+$"#, options: .regularExpression) != nil
            if rest.isEmpty || (isTag && !CommandParser.verbs.contains(rest.lowercased())) { return [] }
            line = rest
        }
        guard let p = CommandParser.parse(line, width: width, height: height, index: count) else {
            if !stripped.isEmpty { prose.append(stripped) }
            return []
        }
        count += 1
        return [p]
    }
}
