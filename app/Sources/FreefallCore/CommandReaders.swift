import Foundation

// The readers of `CommandParser`: one small function per verb, listed in `CommandParser.readers`.
// Mirror of the readers in `freefall/command_readers.py`.

/// A cleaned line on its way to the reader of its verb (`CommandParser.readers`).
struct Line {
    var verb: String  // after aliases; `ink circle` is read as `circle`
    let word: String  // as written: "Click", "rightclick"
    var rest: String
    let raw: String
    let index: Int
    let width: Int?
    let height: Int?

    /// Split like the engine's `[\s,]+`: on a comma or any space, by code point.
    var tokens: [String] {
        rest.unicodeScalars.split(whereSeparator: { $0 == "," || CommandParser.space.contains($0) }).map { String(String.UnicodeScalarView($0)) }
    }
    var capitalised: Bool { word.first?.isUppercase == true }  // "Type the query into..." is prose

    func ok(_ c: Command) -> ParsedLine { ParsedLine(raw: raw, index: index, result: .command(c)) }
    func bad(_ r: String) -> ParsedLine { ParsedLine(raw: raw, index: index, result: .rejected(r)) }
    func inBounds(_ x: Int, _ y: Int) -> Bool {
        guard let w = width, let h = height else { return x >= 0 && y >= 0 }
        return x >= 0 && x < w && y >= 0 && y < h
    }
}

extension CommandParser {
    static func typeProblem(_ text: String) -> String? {
        if text.isEmpty { return "type needs text" }
        return text.unicodeScalars.count > maxTypeChars ? "type text longer than \(maxTypeChars) chars" : nil
    }

    static func openProblem(_ text: String) -> String? {
        let printable = !text.unicodeScalars.contains { CharacterSet.controlCharacters.contains($0) }
        if !text.trimmingCharacters(in: space).isEmpty, text.unicodeScalars.count <= maxOpenChars, printable { return nil }
        return "open needs an app or folder name (1-\(maxOpenChars) printable chars)"
    }

    /// `type "text"`, `say "..."`, `done "..."`, `note "..."`, `open "Safari"`.
    static func text(_ make: @escaping (String) -> Command, problem: ((String) -> String?)? = nil) -> Reader {
        { l in
            if !isQuoted(l.rest), l.capitalised { return nil }
            var r = l.rest
            if r.hasPrefix(":") { r = String(r.dropFirst()).trimmingCharacters(in: space) }
            if unterminatedQuote(r) { return l.bad("unterminated quoted string") }
            let text = unquote(r)
            if let why = problem?(text) { return l.bad(why) }
            return l.ok(make(text))
        }
    }

    static let typeText = text({ .type(text: $0) }, problem: typeProblem)

    static func readType(_ l: Line) -> ParsedLine? {
        if l.rest.hasPrefix("#") { return element(l) }
        // The brain binds `type in "Field" "text"` to `type #N`; a raw one is never typed word for word.
        if l.rest.range(of: #"^in\s+["']"#, options: .regularExpression) != nil { return l.bad("type in needs \"Field\" \"text\"") }
        return typeText(l)
    }

    /// An optional quoted label after a point (mirror of `_label`): "" when
    /// absent, nil when the tail is not one short quoted string.
    static func label(_ raw: String) -> String? {
        var tail = raw.trimmingCharacters(in: space)
        if tail.hasPrefix(":") { tail = String(tail.dropFirst()).trimmingCharacters(in: space) }
        if tail.isEmpty { return "" }
        guard isQuoted(tail) else { return nil }
        let text = unquote(tail).split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        guard text.count <= maxLabelChars, !text.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) })
        else { return nil }
        return text
    }

    // MARK: element lines

    static let elementTails: [String: (Line, Int, String) -> ParsedLine] = [
        "point": pointTail, "press": pressTail, "click": pressTail, "focus": focusTail, "type": typeTail,
    ]

    static func pointTail(_ l: Line, _ n: Int, _ tail: String) -> ParsedLine {
        guard let label = label(tail) else { return l.bad("point #N takes an optional quoted label: point #N \"label\"") }
        return l.ok(.pointElement(n: n, label: label))
    }

    static func pressTail(_ l: Line, _ n: Int, _ tail: String) -> ParsedLine {
        if rightClicks.contains(l.word.lowercased()) || !tail.isEmpty {
            return l.bad("press #N takes no options; use coordinates for right or multiple clicks")
        }
        return l.ok(.pressElement(n: n))
    }

    static func focusTail(_ l: Line, _ n: Int, _ tail: String) -> ParsedLine {
        tail.isEmpty ? l.ok(.focusElement(n: n)) : l.bad("focus #N takes no options")
    }

    static func typeTail(_ l: Line, _ n: Int, _ tail: String) -> ParsedLine {
        var t = tail
        if t.hasPrefix(":") { t = String(t.dropFirst()).trimmingCharacters(in: space) }
        guard isQuoted(t) else { return l.bad("type #N needs quoted text: type #N \"text\"") }
        let text = unquote(t)
        if let why = typeProblem(text) { return l.bad(why) }
        return l.ok(.typeElement(n: n, text: text))
    }

    /// `press #N`, `click #N`, `type #N "text"`, `focus #N`, `point #N` (mirror of `_element_line`).
    static func element(_ l: Line) -> ParsedLine? {
        guard let m = l.rest.range(of: #"^#(\d{1,6})\b"#, options: .regularExpression),
              let n = Int(l.rest[l.rest.index(after: m.lowerBound)..<m.upperBound])
        else {
            return l.capitalised ? nil : l.bad("\(l.verb) needs #N (an element id from the table)")
        }
        guard (1...maxElementID).contains(n) else { return l.bad("no element #\(n) in the table") }
        return elementTails[l.verb]?(l, n, String(l.rest[m.upperBound...]).trimmingCharacters(in: space))
    }

    static func readPoint(_ l: Line) -> ParsedLine? {
        if l.rest.hasPrefix("#") { return element(l) }
        // `point X Y "label"`. The brain's pointer lane (`point "..."`) never reaches the client.
        guard let m = l.rest.range(of: #"^-?\d+(?:\.\d+)?[\s,]+-?\d+(?:\.\d+)?"#, options: .regularExpression) else {
            return l.capitalised ? nil : l.bad("point needs X Y or #N")
        }
        let parts = l.rest[m].split(whereSeparator: { $0 == " " || $0 == "," || $0 == "\t" }).map(String.init)
        guard let xy = nums(parts, 2) else { return l.bad("point needs X Y") }
        if !l.inBounds(xy[0], xy[1]) { return l.bad("point \(xy[0]),\(xy[1]) outside screenshot") }
        guard let label = label(String(l.rest[m.upperBound...])) else {
            return l.bad("point X Y takes an optional quoted label: point X Y \"label\"")
        }
        return l.ok(.pointAt(x: xy[0], y: xy[1], label: label))
    }

    // MARK: ink

    static let shapes: [String: (count: Int, need: String, read: (Line, [Int]) -> ParsedLine)] = [
        "circle": (3, "circle needs X Y R", circle), "arrow": (4, "arrow needs X1 Y1 X2 Y2", arrow),
        "highlight": (4, "highlight needs X Y W H", highlight),
    ]

    static func circle(_ l: Line, _ v: [Int]) -> ParsedLine {
        if !l.inBounds(v[0], v[1]) { return l.bad("circle centre \(v[0]),\(v[1]) outside screenshot") }
        return v[2] <= 0 ? l.bad("circle needs a positive R") : l.ok(.circle(x: v[0], y: v[1], r: v[2]))
    }

    static func arrow(_ l: Line, _ v: [Int]) -> ParsedLine {
        if !(l.inBounds(v[0], v[1]) && l.inBounds(v[2], v[3])) { return l.bad("arrow point outside screenshot") }
        if v[0] == v[2] && v[1] == v[3] { return l.bad("arrow needs two different points") }
        return l.ok(.arrow(x1: v[0], y1: v[1], x2: v[2], y2: v[3]))
    }

    static func highlight(_ l: Line, _ v: [Int]) -> ParsedLine {
        if !l.inBounds(v[0], v[1]) { return l.bad("highlight corner \(v[0]),\(v[1]) outside screenshot") }
        if v[2] <= 0 || v[3] <= 0 { return l.bad("highlight needs positive W H") }
        return l.ok(.highlight(x: v[0], y: v[1], w: v[2], h: v[3]))
    }

    /// `circle X Y R`, `arrow X1 Y1 X2 Y2`, `highlight X Y W H`. A line that does
    /// not start with a number is prose.
    static func readShape(_ l: Line) -> ParsedLine? {
        let tokens = l.tokens
        guard leadsWithNumber(tokens), let shape = shapes[l.verb] else { return nil }
        guard tokens.count == shape.count, let v = nums(tokens, shape.count) else { return l.bad(shape.need) }
        return shape.read(l, v)
    }

    static func readClear(_ l: Line) -> ParsedLine? { l.rest.isEmpty ? l.ok(.clearInk) : nil }

    static func readReadBack(_ l: Line) -> ParsedLine? { l.rest.isEmpty ? l.ok(.readBack) : nil }

    /// `ink circle ...`: the same lines with an `ink ` prefix.
    static func readInk(_ l: Line) -> ParsedLine? {
        guard let sr = l.rest.range(of: #"^[A-Za-z_]+"#, options: .regularExpression),
              inkVerbs.contains(l.rest[sr].lowercased()),
              l.rest[sr.upperBound...].first.map({ !$0.isNumber && !$0.isLetter }) ?? true,
              let read = readers[l.rest[sr].lowercased()]
        else {
            return l.capitalised ? nil : l.bad("ink needs circle, arrow, highlight or clear")
        }
        var inner = l
        inner.verb = l.rest[sr].lowercased()
        inner.rest = String(l.rest[sr.upperBound...]).trimmingCharacters(in: space)
        return read(inner)
    }

    // MARK: pointer, keys, wait, task

    static func readMove(_ l: Line) -> ParsedLine? {
        let tokens = l.tokens
        guard let xy = nums(tokens, 2) else { return leadsWithNumber(tokens) ? l.bad("\(l.verb) needs X Y") : nil }
        if !l.inBounds(xy[0], xy[1]) { return l.bad("point \(xy[0]),\(xy[1]) outside screenshot") }
        return l.ok(l.verb == "move" ? .move(x: xy[0], y: xy[1]) : .double(x: xy[0], y: xy[1]))
    }

    /// The options after `click X Y`: a button word and `xN`. A refusal when one is unknown or N is not 1-3.
    static func clickOptions(_ options: ArraySlice<String>, right: Bool) -> (button: MouseButton, count: Int, refusal: String?) {
        var button: MouseButton = right ? .right : .left
        var count = 1
        for t in options {
            let tl = t.lowercased()
            if let b = MouseButton(rawValue: tl) {
                button = b
            } else if tl.range(of: #"^x\d+$"#, options: .regularExpression) != nil, let n = Int(tl.dropFirst()) {
                count = n
            } else {
                return (button, count, "unknown click option '\(t)'")
            }
        }
        return (button, count, (1...3).contains(count) ? nil : "click count must be 1-3")
    }

    static func readClick(_ l: Line) -> ParsedLine? {
        if l.rest.hasPrefix("#") { return element(l) }
        let tokens = l.tokens
        guard let xy = nums(tokens, 2) else { return leadsWithNumber(tokens) ? l.bad("click needs X Y") : nil }
        if !l.inBounds(xy[0], xy[1]) { return l.bad("point \(xy[0]),\(xy[1]) outside screenshot") }
        let o = clickOptions(tokens.dropFirst(2), right: rightClicks.contains(l.word.lowercased()))
        if let why = o.refusal { return l.bad(why) }
        return l.ok(.click(x: xy[0], y: xy[1], button: o.button, count: o.count))
    }

    static func readDrag(_ l: Line) -> ParsedLine? {
        guard let v = nums(l.tokens, 4) else { return l.bad("drag needs X1 Y1 X2 Y2") }
        if !(l.inBounds(v[0], v[1]) && l.inBounds(v[2], v[3])) { return l.bad("drag point outside screenshot") }
        return l.ok(.drag(x1: v[0], y1: v[1], x2: v[2], y2: v[3]))
    }

    static func readScroll(_ l: Line) -> ParsedLine? {
        guard let v = nums(l.tokens, 4) else { return l.bad("scroll needs X Y DX DY") }
        if !l.inBounds(v[0], v[1]) { return l.bad("scroll point outside screenshot") }
        return l.ok(.scroll(x: v[0], y: v[1], dx: v[2], dy: v[3]))
    }

    static func readInspect(_ l: Line) -> ParsedLine? {
        guard let v = nums(l.tokens, 4) else { return l.bad("inspect needs X Y W H") }
        if v[2] <= 0 || v[3] <= 0 { return l.bad("inspect needs positive W H") }
        return l.ok(.inspect(x: v[0], y: v[1], w: v[2], h: v[3]))
    }

    static func readPress(_ l: Line) -> ParsedLine? {
        if l.rest.hasPrefix("#") { return element(l) }
        guard let first = l.tokens.first else { return l.bad("press needs KEY[+KEY]") }
        if !l.rest.contains("+") && l.tokens.count > 1 { return l.bad("press takes one key or combo") }
        let combo = l.rest.contains("+") ? Keys.parseCombo(l.rest.replacingOccurrences(of: " ", with: "")) : Keys.parseCombo(first)
        guard let keys = combo else { return l.bad("unknown key in '\(l.rest)'") }
        return l.ok(.press(keys: keys))
    }

    static func holdMouse(_ l: Line, _ tokens: [String]) -> ParsedLine {
        if l.verb == "release" { return l.ok(.releaseMouse) }
        let b = tokens.count > 1 ? tokens[1].lowercased() : "left"
        guard let button = MouseButton(rawValue: b) else { return l.bad("unknown mouse button '\(tokens[1])'") }
        return l.ok(.holdMouse(button: button))
    }

    static func readHold(_ l: Line) -> ParsedLine? {
        let tokens = l.tokens
        guard let first = tokens.first else { return l.bad("\(l.verb) needs KEY") }
        if first.lowercased() == "mouse" { return holdMouse(l, tokens) }
        if l.verb == "release", first.lowercased() == "all" { return l.ok(.release(key: "all")) }
        guard let key = Keys.normalize(first) else { return l.bad("unknown key '\(first)'") }
        if l.verb == "hold", !Keys.isModifier(key) { return l.bad("hold takes a modifier key or mouse, not '\(first)'") }
        return l.ok(l.verb == "hold" ? .hold(key: key) : .release(key: key))
    }

    /// `find file "name"`, `menu "A > B"` and `select [last] "text"`: one quoted argument, kept exactly. Any other `find` is the brain's own seek line.
    static func readReach(_ l: Line) -> ParsedLine? {
        let pattern = ["find": #"^file\s+"#, "select": #"^last\s+"#][l.verb]  // what may come before the quoted text
        let lead = pattern.flatMap { l.rest.range(of: $0, options: [.regularExpression, .caseInsensitive]) }
        if l.verb == "find", lead == nil { return nil }
        let arg = lead.map { String(l.rest[$0.upperBound...]) } ?? l.rest
        let what = l.verb == "find" ? "find file" : l.verb
        guard isQuoted(arg) else { return l.capitalised ? nil : l.bad("\(what) needs a quoted name") }
        let text = unquote(arg)
        let printable = !text.unicodeScalars.contains { CharacterSet.controlCharacters.contains($0) }
        guard !text.trimmingCharacters(in: space).isEmpty, text.unicodeScalars.count <= maxOpenChars, printable else {
            return l.bad("\(l.verb) needs 1-\(maxOpenChars) printable characters")
        }
        switch l.verb {
        case "find": return l.ok(.findFile(name: text))
        case "select": return l.ok(.selectText(text: text, last: lead != nil))
        default: return l.ok(.menuRun(spec: text))
        }
    }

    static func readWait(_ l: Line) -> ParsedLine? {
        guard let v = nums(l.tokens, 1) else { return l.bad("wait needs MS") }
        if !(0...maxWaitMs).contains(v[0]) { return l.bad("wait must be 0-\(maxWaitMs) ms") }
        return l.ok(.wait(ms: v[0]))
    }

    static func readTask(_ l: Line) -> ParsedLine? {
        let parts = l.rest.split(separator: " ", maxSplits: 1).map(String.init)
        let sub = parts.first?.lowercased() ?? ""
        let tail = parts.count > 1 ? parts[1] : ""
        switch sub {
        case "add":
            if unterminatedQuote(tail) { return l.bad("unterminated quoted string") }
            let text = unquote(tail)
            return text.isEmpty ? l.bad("task add needs text") : l.ok(.taskAdd(text: text))
        case "activate", "done":
            let tid = tail.trimmingCharacters(in: space).trimmingCharacters(in: CharacterSet(charactersIn: "\""))
            guard let id = Int(tid), id >= 0 else { return l.bad("task \(sub) needs a numeric ID") }
            return l.ok(sub == "activate" ? .taskActivate(id: id) : .taskDone(id: id))
        default:
            return l.bad("task needs add|activate|done")
        }
    }
}
