import AppKit
import ApplicationServices
import FreefallCore

/// What one read found: its text, nothing, or a place that may hold a password and is not read.
public enum SelectionReading: Equatable {
    case text(String)
    case nothing
    case secret
}

public protocol SelectionSource {
    func selected() -> SelectionReading
    func clipboardText() -> SelectionReading
}

/// "Translate what I selected", "reply with what I copied": the selected text or the clipboard goes with a request
/// only when his own words ask for it, so nothing is asked. Never from a secure field, a clipboard marked secret, or
/// (the engine checks the app) a password manager.
public enum Selection {
    public static let limit = 4000
    static let secretTypes: Set<String> = ["org.nspasteboard.ConcealedType", "org.nspasteboard.TransientType"]
    static let selectionWords: Set<String> = [
        "selected", "selection", "highlighted", "seleccioné", "seleccionado", "seleccionada", "seleccionados", "seleccionadas",
        "selección", "resaltado", "resaltada", "resaltados", "resaltadas", "marqué",
    ]
    static let clipboardWords: Set<String> = ["copied", "clipboard", "copié", "copiado", "copiada", "copiados", "copiadas", "portapapeles"]
    /// Commands that act on the thing and need no text: "paste what I copied", "delete the selected emails".
    static let chores: Set<String> = [
        "paste", "pasted", "clear", "empty", "history", "copy", "cut", "delete", "remove", "open", "move", "drag", "close", "archive", "trash",
        "pega", "pégalo", "pégala", "pegar", "pegue", "borra", "borrar", "elimina", "limpia", "vacía", "vacia", "historial",
        "copia", "copiar", "corta", "cortar", "abre", "abrir", "mueve", "mover", "arrastra", "cierra", "archiva",
    ]
    /// Words that work on the text itself; one before a chore still asks: "translate what I copied and paste it".
    static let onText: Set<String> = [
        "translate", "summarize", "summarise", "rewrite", "rephrase", "answer", "reply", "respond", "explain", "read", "proofread",
        "correct", "fix", "shorten", "improve", "search", "simplify", "paraphrase",
        "traduce", "traducir", "resume", "resumir", "responde", "contesta", "reescribe", "explica", "lee", "corrige", "mejora",
        "busca", "acorta", "simplifica", "parafrasea",
    ]
    static let thisWords: Set<String> = ["this", "esto"]
    static let onThis: Set<String> = [
        "translate", "summarize", "summarise", "rewrite", "explain", "put", "search", "look",
        "traduce", "resume", "reescribe", "explica", "pon", "busca",
    ]
    static let phrases = [("acabo de copiar", "copiada"), ("acabo de seleccionar", "seleccionada")]

    public struct Kinds: OptionSet, Equatable {
        public let rawValue: Int
        public init(rawValue: Int) { self.rawValue = rawValue }
        public static let selection = Kinds(rawValue: 1)
        public static let clipboard = Kinds(rawValue: 2)
        /// "translate this": the selection, but only when something is selected.
        public static let ifAny = Kinds(rawValue: 4)
    }

    /// What goes with the request: `""` when there was nothing, nil when not asked or not read (then `withheld` names it).
    public struct Carried: Equatable {
        public var selected: String?
        public var clipboard: String?
        public var cut: [String]?
        public var withheld: [String]?
    }

    /// His final words, by their words alone, a sentence at a time. "select all", "copy this" and "paste what I copied" are
    /// commands and ask for nothing.
    public static func asks(_ words: String) -> Kinds {
        var text = words.precomposedStringWithCanonicalMapping.lowercased()
        for (said, word) in phrases { text = text.replacingOccurrences(of: said, with: word) }
        return text.split { ".!?;¿¡".contains($0) }.reduce(into: Kinds()) { $0.formUnion(sentence(Array($1.split { !$0.isLetter }.map(String.init)))) }
    }

    private static func sentence(_ said: [String]) -> Kinds {
        func first(_ set: Set<String>) -> Int? { said.firstIndex { set.contains($0) } }
        if let chore = first(chores), first(onText).map({ $0 > chore }) ?? true { return [] }
        var kinds: Kinds = []
        if first(selectionWords) != nil { kinds.insert(.selection) }
        if first(clipboardWords) != nil { kinds.insert(.clipboard) }
        if !kinds.contains(.selection), first(thisWords) != nil, first(onThis) != nil { kinds.insert(.ifAny) }
        return kinds
    }

    /// Reads only what the words ask for; nil when they ask for nothing. In a password app (by its name, in the engine's
    /// list) or when the app or the list is not known, nothing is read at all.
    public static func gather(for words: String, from source: SelectionSource, app: String?, passwordApps: [String]?) -> Carried? {
        let asked = asks(words)
        guard !asked.isEmpty else { return nil }
        let blocked = isPasswordApp(app, passwordApps)
        func read(_ reading: () -> SelectionReading) -> SelectionReading { blocked ? .secret : reading() }
        var carried = Carried()
        if asked.contains(.selection) {
            carried.take(read(source.selected), kind: "selected")
        } else if asked.contains(.ifAny), !blocked, case .text(let t) = source.selected() {
            carried.take(.text(t), kind: "selected")
        }
        if asked.contains(.clipboard) { carried.take(read(source.clipboardText), kind: "clipboard") }
        return carried
    }

    /// True when the app's name holds a listed name (letters and digits only, no accents), or when either is not known.
    static func isPasswordApp(_ app: String?, _ list: [String]?) -> Bool {
        guard let app, let list else { return true }
        let name = app.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: nil).lowercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }
        return list.contains { name.contains($0) }
    }

    public static func read(selected text: String?, secure: Bool) -> SelectionReading {
        secure ? .secret : reading(text)
    }

    /// `string` is nil when the clipboard holds no text (a picture, a file).
    public static func read(clipboard string: String?, types: [String]) -> SelectionReading {
        types.contains { secretTypes.contains($0) } ? .secret : reading(string)
    }

    private static func reading(_ text: String?) -> SelectionReading {
        text.map { $0.isEmpty ? .nothing : .text($0) } ?? .nothing
    }
}

extension Selection.Carried {
    fileprivate mutating func take(_ reading: SelectionReading, kind: String) {
        var text: String?
        switch reading {
        case .secret: withheld = (withheld ?? []) + [kind]
        case .nothing: text = ""
        case .text(let t):
            text = String(String.UnicodeScalarView(t.unicodeScalars.prefix(Selection.limit)))
            if text != t { cut = (cut ?? []) + [kind] }
        }
        if kind == "selected" { selected = text } else { clipboard = text }
    }
}

/// The real Mac: the focused element of the app he works in, and the general pasteboard.
struct LiveSelection: SelectionSource {
    let pid: pid_t?

    func selected() -> SelectionReading {
        guard AXPermission.trusted, let pid, let field = AXNode.application(pid: pid).focused else { return .nothing }
        return Selection.read(selected: field.string(kAXSelectedTextAttribute), secure: field.isSecure)
    }

    func clipboardText() -> SelectionReading {
        let board = NSPasteboard.general
        return Selection.read(clipboard: board.string(forType: .string), types: board.types?.map(\.rawValue) ?? [])
    }
}

extension ClientSession {
    /// A typed request, with the selected text or the clipboard when the words ask for them.
    public func sendTypedRequest(_ text: String) {
        resumeInput()
        let app = front.resolve()
        let c = Selection.gather(for: text, from: LiveSelection(pid: app?.pid), app: app?.name, passwordApps: front.passwordApps)
        send(EventType.inputTextAppend, InputTextAppend(text: text, selected: c?.selected, clipboard: c?.clipboard,
                                                        cut: c?.cut, withheld: c?.withheld))
    }
}
