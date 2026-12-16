import Foundation
import Testing
@testable import FreefallCore

extension Command {
    /// The verb and arguments the way protocol/commands.cases.json writes them (the engine's names).
    var wire: [Any] {
        switch self {
        case .move(let x, let y): return ["move", ["x": x, "y": y]]
        case .double(let x, let y): return ["double", ["x": x, "y": y]]
        case .click(let x, let y, let b, let n): return ["click", ["x": x, "y": y, "button": b.rawValue, "count": n] as [String: Any]]
        case .drag(let x1, let y1, let x2, let y2): return ["drag", ["x1": x1, "y1": y1, "x2": x2, "y2": y2]]
        case .scroll(let x, let y, let dx, let dy): return ["scroll", ["x": x, "y": y, "dx": dx, "dy": dy]]
        case .type(let t): return ["type", ["text": t]]
        case .press(let k): return ["press", ["keys": k]]
        case .hold(let k): return ["hold", ["key": k, "modifier": true] as [String: Any]]
        case .release(let k): return ["release", (k == "all" ? ["key": k] : ["key": k, "modifier": Keys.isModifier(k)]) as [String: Any]]
        case .holdMouse(let b): return ["hold", ["key": "mouse", "button": b.rawValue, "modifier": false] as [String: Any]]
        case .releaseMouse: return ["release", ["key": "mouse", "button": "left", "modifier": false] as [String: Any]]
        case .wait(let ms): return ["wait", ["ms": ms]]
        case .inspect(let x, let y, let w, let h): return ["inspect", ["x": x, "y": y, "w": w, "h": h]]
        case .say(let t): return ["say", ["text": t]]
        case .done(let t): return ["done", ["text": t]]
        case .note(let t): return ["note", ["text": t]]
        case .taskAdd(let t): return ["task", ["op": "add", "text": t]]
        case .taskActivate(let id): return ["task", ["op": "activate", "id": id] as [String: Any]]
        case .taskDone(let id): return ["task", ["op": "done", "id": id] as [String: Any]]
        case .pressElement(let n): return ["el_press", ["el": n]]
        case .typeElement(let n, let t): return ["el_type", ["el": n, "text": t] as [String: Any]]
        case .focusElement(let n): return ["el_focus", ["el": n]]
        case .open(let t): return ["open", ["text": t]]
        case .findFile(let n): return ["file_find", ["text": n]]
        case .menuRun(let s): return ["menu_run", ["text": s]]
        case .selectText(let t, let last): return ["select", ["text": t, "last": last] as [String: Any]]
        case .pointAt(let x, let y, let l): return ["point_at", ["x": x, "y": y, "label": l] as [String: Any]]
        case .pointElement(let n, let l): return ["el_point", ["el": n, "label": l] as [String: Any]]
        case .circle(let x, let y, let r): return ["circle", ["x": x, "y": y, "r": r]]
        case .arrow(let x1, let y1, let x2, let y2): return ["arrow", ["x1": x1, "y1": y1, "x2": x2, "y2": y2]]
        case .highlight(let x, let y, let w, let h): return ["highlight", ["x": x, "y": y, "w": w, "h": h]]
        case .clearInk: return ["clear", [String: Any]()]
        case .readBack: return ["readback", [String: Any]()]
        }
    }
}

/// The lines in protocol/commands.cases.json, read by tests/test_commands.py as well.
@Suite struct ParserTests {
    static func cases() throws -> [[String: Any]] {
        var dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        while !FileManager.default.fileExists(atPath: dir.appendingPathComponent("protocol/commands.cases.json").path) {
            guard dir.path != "/" else { throw CocoaError(.fileNoSuchFile) }
            dir = dir.deletingLastPathComponent()
        }
        let data = try Data(contentsOf: dir.appendingPathComponent("protocol/commands.cases.json"))
        return (try JSONSerialization.jsonObject(with: data) as? [String: Any])?["cases"] as? [[String: Any]] ?? []
    }

    static func json(_ v: Any) throws -> String {
        String(decoding: try JSONSerialization.data(withJSONObject: [v], options: [.sortedKeys, .withoutEscapingSlashes]), as: UTF8.self)
    }

    @Test func everyLineOfTheSharedListIsReadAsTheListSays() throws {
        var wrong: [String] = []
        for c in try Self.cases() {
            let line = c["line"] as? String ?? ""
            var got: Any = NSNull()
            switch CommandParser.parse(line, width: c["w"] as? Int, height: c["h"] as? Int)?.result {
            case .command(let cmd)?: got = cmd.wire
            case .rejected(let why)?: got = why
            case nil: break
            }
            let want = c["mac"] ?? c["want"] ?? NSNull()
            if try Self.json(got) != Self.json(want) { wrong.append("\(line): \(got), the list says \(want)") }
        }
        #expect(wrong.isEmpty, "\(wrong)")
    }

    @Test func everyVerbOfTheMacHasACaseInTheSharedList() throws {
        let words = Set(try Self.cases().compactMap { ($0["line"] as? String)?.split(separator: " ").first?.lowercased() })
        let missing = Set(CommandParser.readers.keys).union(CommandParser.verbAliases.keys).subtracting(words)
        #expect(missing.isEmpty, "\(missing.sorted())")
    }

    @Test func streamingLineParser() {
        var p = LineParser(width: 1280, height: 800)
        var got: [Command] = []
        for chunk in ["Sure.\n```\ncli", "ck 10 20\ntype \"J", "ev\"\n``", "`\npress ret", "urn"] {
            got += p.feed(chunk).compactMap(\.command)
        }
        #expect(got == [.click(x: 10, y: 20, button: .left, count: 1), .type(text: "Jev")])
        got += p.flush().compactMap(\.command)
        #expect(got.last == .press(keys: ["return"]))
        #expect(p.prose == ["Sure."])
        #expect(p.count == 3)
    }

    @Test func keys() {
        #expect(Keys.normalize("Ctrl") == "control")
        #expect(Keys.normalize("⌘") == "cmd")
        #expect(Keys.normalize("nope") == nil)
        #expect(Keys.parseCombo("+") == nil)
        #expect(Keys.parseCombo("plus") == ["+"])
        #expect(Keys.parseCombo("cmd++") == ["cmd", "+"])
        #expect(Keys.parseCombo("cmd+plus") == ["cmd", "+"])
        #expect(Keys.flags(for: ["cmd", "shift"]) == 0x0012_0000)
        #expect(Keys.codes["return"] == 36)
    }
}
