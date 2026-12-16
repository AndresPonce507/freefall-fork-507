import Testing
@testable import FreefallClient

/// Pure: which words ask for the selection or the clipboard, and what is read for them. No real clipboard or app.
@Suite struct SelectionTests {
    final class Fake: SelectionSource {
        var selection: SelectionReading = .nothing
        var clipboard: SelectionReading = .nothing
        var reads: [String] = []
        func selected() -> SelectionReading { reads.append("selected"); return selection }
        func clipboardText() -> SelectionReading { reads.append("clipboard"); return clipboard }
    }

    /// The words he says. A paste or a chore sends nothing; a command that only acts on the selection needs no text.
    static let said: [(String, Selection.Kinds)] = [
        ("translate what I selected", .selection), ("reply with what I copied", .clipboard), ("paste what I copied", []),
        ("paste what I copied into the password field", []), ("clear the clipboard", []), ("show my clipboard history", []),
        ("translate what I copied and paste it here", .clipboard), ("paste it. translate what I copied", .clipboard),
        ("copy the selected row", []), ("delete the selected emails", []), ("open the highlighted link", []),
        ("move the selected files to the trash", []), ("put this address in Maps", .ifAny), ("translate this", .ifAny),
        ("summarize the highlighted text and the clipboard", [.selection, .clipboard]),
        ("explica lo que marqué", .selection), ("responde con lo que copié", .clipboard), ("pega lo que copié", []),
        ("pega lo que copié en el chat de Juan", []), ("borra el portapapeles", []), ("muestra el historial del portapapeles", []),
        ("traduce lo que copié y pégalo aquí", .clipboard), ("copia la fila seleccionada", []), ("borra los correos seleccionados", []),
        ("abre el enlace resaltado", []), ("mueve los archivos seleccionados a la papelera", []), ("pon esto en Maps", .ifAny),
        ("traduce esto", .ifAny), ("traduce la frase seleccionada", .selection), ("busca la dirección copiada en Maps", .clipboard),
        ("resume los párrafos seleccionados", .selection), ("responde con lo que acabo de copiar", .clipboard),
        ("Traduce la selección", .selection), ("lee lo que seleccioné, resaltado", .selection),
        ("select all", []), ("copy this", []), ("selecciona todo", []), ("scroll down", []),
        ("what does this mean", .ifAny), ("read this", .ifAny), ("reply to this", .ifAny), ("qué significa esto", .ifAny),
        ("click this", []), ("scroll this", []),
    ]

    @Test func theWordsHeReallySaysInBothLanguagesAskForWhatTheyNeed() {
        for (words, kinds) in Self.said { #expect(Selection.asks(words) == kinds, "\(words)") }
    }

    @Test func aRequestCarriesTheTextItAsksForAndNoOtherReadsAnything() {
        let mac = Fake()
        mac.selection = .text("one\n\"two\"")
        mac.clipboard = .text(String(repeating: "é", count: Selection.limit + 1))
        func gather(_ words: String) -> Selection.Carried? { Selection.gather(for: words, from: mac, app: "Notes", passwordApps: ["1password"]) }
        #expect(gather("scroll down") == nil && gather("paste what I copied") == nil && mac.reads.isEmpty)
        let both = gather("translate what I selected and what I copied")
        #expect(both?.selected == "one\n\"two\"" && both?.clipboard?.unicodeScalars.count == Selection.limit)
        #expect(both?.cut == ["clipboard"] && both?.withheld == nil && mac.reads == ["selected", "clipboard"])
        mac.reads = []
        mac.selection = .nothing
        #expect(gather("translate the selection")?.selected == "" && mac.reads == ["selected"])
        #expect(gather("translate this")?.selected == nil && mac.reads == ["selected", "selected"])  // nothing selected: nothing is said
        mac.selection = .text("hola")
        #expect(gather("traduce esto")?.selected == "hola" && gather("traduce esto")?.clipboard == nil)
    }

    /// The Mac decides by the name of the app in front, before it reads anything, whatever the engine last heard.
    @Test func nothingIsReadInAPasswordAppOrWhenTheAppOrTheListIsNotKnown() {
        let list = ["1password", "contrasenas"]
        let rows: [(app: String?, list: [String]?, read: Bool)] = [
            ("1Password 8", list, false), ("Contraseñas", list, false), ("Safari", list, true),  // one open behind Safari is not in front
            ("Safari", nil, false), (nil, list, false),
        ]
        for row in rows {
            let mac = Fake()
            mac.selection = .text("recovery codes")
            let got = Selection.gather(for: "translate what I selected and what I copied", from: mac, app: row.app, passwordApps: row.list)
            #expect(mac.reads.isEmpty == !row.read && (got?.withheld == nil) == row.read, "\(row.app ?? "nil")")
            if !row.read { #expect(got?.withheld == ["selected", "clipboard"] && got?.selected == nil) }
        }
        let mac = Fake()
        let silent = Selection.gather(for: "translate this", from: mac, app: "1Password", passwordApps: list)
        #expect(mac.reads.isEmpty && silent?.selected == nil && silent?.withheld == nil)
    }

    @Test func aSecretPlaceIsNeverReadAndIsToldAsWithheld() {
        let mac = Fake()
        mac.selection = .secret
        mac.clipboard = .secret
        let got = Selection.gather(for: "use what I selected and what I copied", from: mac, app: "Notes", passwordApps: [])
        #expect(got?.selected == nil && got?.clipboard == nil && got?.withheld == ["selected", "clipboard"])
        let plain = ["public.utf8-plain-text"]
        #expect(Selection.read(clipboard: "hunter2", types: plain + ["org.nspasteboard.ConcealedType"]) == .secret)
        #expect(Selection.read(clipboard: "123456", types: ["org.nspasteboard.TransientType"]) == .secret)
        #expect(Selection.read(selected: "hunter2", secure: true) == .secret)
        #expect(Selection.read(clipboard: "hello", types: plain) == .text("hello"))
        #expect(Selection.read(clipboard: nil, types: ["public.png"]) == .nothing)  // a picture
        #expect(Selection.read(selected: "", secure: false) == .nothing)
    }
}
