import Testing
@testable import FreefallCore

@Suite struct MappingAndPlanTests {
    let main = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1512, heightPt: 982, scale: 2)

    @Test func frameSizeCapsLongEdge() {
        let (w, h) = Mapping.frameSize(widthPt: 1512, heightPt: 982, scale: 2)
        #expect(w == 1280)
        #expect(h == 831)
        let (w2, h2) = Mapping.frameSize(widthPt: 800, heightPt: 600, scale: 1)
        #expect(w2 == 800 && h2 == 600)
    }

    @Test func toGlobalAndBack() {
        let m = Mapping(shotW: 1280, shotH: 831, display: main)
        let p = m.toGlobal(640, 415)
        #expect(abs(p.x - 756.6) < 0.2)
        #expect(abs(p.y - 491.0) < 0.6)
        let s = m.toShot(p.x, p.y)
        #expect(s?.x == 640)
        #expect(s?.y == 415)
        // clamps outside points
        let c = m.toGlobal(-50, 99999)
        #expect(c.x > 0 && c.y < 982)
    }

    @Test func secondaryDisplayWithNegativeOrigin() {
        let left = DisplayGeometry(id: 2, x: -1920, y: -200, widthPt: 1920, heightPt: 1080, scale: 1)
        let m = Mapping(shotW: 1280, shotH: 720, display: left)
        let p = m.toGlobal(0, 0)
        #expect(abs(p.x - (-1919.2)) < 0.1)
        #expect(abs(p.y - (-199.25)) < 0.06)
        #expect(m.toShot(10, 10) == nil)  // that point is on the main display
        #expect(left.contains(-5, 0))
        #expect(!left.contains(5, 0))
    }

    @Test func planClickAndDouble() throws {
        var held = HeldState()
        let m = Mapping(shotW: 1512, shotH: 982, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 1512, heightPt: 982, scale: 1))
        let evs = try EventPlanner.plan(.click(x: 10, y: 20, button: .left, count: 1), mapping: m, held: &held)
        #expect(evs.map(\.kind) == [.mouseMove, .mouseDown, .mouseUp])
        #expect(evs[1].x == 10.5)
        let dbl = try EventPlanner.plan(.double(x: 10, y: 20), mapping: m, held: &held)
        #expect(dbl.filter { $0.kind == .mouseDown }.map(\.clickState) == [1, 2])
        #expect(throws: EventPlanner.PlanError.noMapping) { try EventPlanner.plan(.move(x: 1, y: 1), mapping: nil, held: &held) }
    }

    @Test func planPressWithHeldModifier() throws {
        var held = HeldState()
        _ = try EventPlanner.plan(.hold(key: "shift"), mapping: nil, held: &held)
        #expect(held.flags == 0x0002_0000)
        let evs = try EventPlanner.plan(.press(keys: ["cmd", "t"]), mapping: nil, held: &held)
        #expect(evs.map(\.describe) == [
            "key_down(cmd=0x37) flags=0x120000",
            "key_down(t=0x11) flags=0x120000",
            "key_up(t=0x11) flags=0x120000",
            "key_up(cmd=0x37) flags=0x20000",
        ])
    }

    @Test func holdMouseMakesMoveADrag() throws {
        var held = HeldState()
        let m = Mapping(shotW: 100, shotH: 100, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 100, heightPt: 100, scale: 1))
        _ = try EventPlanner.plan(.holdMouse(button: .left), mapping: m, held: &held)
        let mv = try EventPlanner.plan(.move(x: 50, y: 50), mapping: m, held: &held)
        #expect(mv.first?.kind == .mouseDrag)
        _ = try EventPlanner.plan(.hold(key: "cmd"), mapping: nil, held: &held)
        #expect(held.names == ["cmd", "mouse_left"])
        let rel = EventPlanner.releaseAll(&held)
        #expect(rel.map(\.kind) == [.mouseUp, .keyUp])
        #expect(held.isEmpty)
    }

    @Test func dragPausesAfterTheFirstPixelsAndRestsOverTheTarget() throws {
        var held = HeldState()
        let m = Mapping(shotW: 400, shotH: 100, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 400, heightPt: 100, scale: 1))
        func plan(_ x2: Int) throws -> [OSEvent] { try EventPlanner.plan(.drag(x1: 0, y1: 50, x2: x2, y2: 50), mapping: m, held: &held) }
        let long = try plan(300)
        #expect(long[3].kind == .mouseDrag && long[3].x == m.toGlobal(4, 50).x && long[4].describe == "sleep(80ms)")
        #expect(long.dropLast().last?.describe == "sleep(150ms)" && long.last?.kind == .mouseUp && long.last?.x == m.toGlobal(300, 50).x)
        #expect(long.filter { $0.kind == .mouseDrag }.count == EventPlanner.dragSteps + 1)
        let short = try plan(6)  // under 10 points: no first-pixels pause
        #expect(short.filter { $0.ms == 80 }.isEmpty && short.filter { $0.kind == .mouseDrag }.count == EventPlanner.dragSteps)
        #expect(short.dropLast().last?.describe == "sleep(150ms)")
        let xs = try plan(20).filter { $0.kind == .mouseDrag }.compactMap(\.x)
        #expect(xs == xs.sorted())  // a short drag never steps back after its first pixels
    }

    @Test func typeChunksAt20UTF16Units() throws {
        var held = HeldState()
        let text = String(repeating: "a", count: 45)
        let evs = try EventPlanner.plan(.type(text: text), mapping: nil, held: &held)
        #expect(evs.map { $0.text?.count ?? 0 } == [20, 20, 5])
        // emoji are 2 UTF-16 units and must not be split
        let e = try EventPlanner.plan(.type(text: String(repeating: "\u{1F600}", count: 11)), mapping: nil, held: &held)
        #expect(e.map { $0.text?.utf16.count ?? 0 } == [20, 2])
    }

    @Test func theMacTypesTheTextTheGuardJudged() throws {
        var held = HeldState()
        func typed(_ s: String) throws -> String { try EventPlanner.plan(.type(text: s), mapping: nil, held: &held).compactMap(\.text).joined() }
        #expect(try typed("a\u{3}b\u{1B}c\u{F701}d\u{7F}e\u{86}") == "abcde")  // keys no one types
        #expect(try typed("a\r\nb\u{B}c\u{85}d\u{2028}e\rf") == "a\nb\nc\nd\ne\nf")  // every line break is one "\n"
        let whole = "\u{1F468}\u{200D}\u{1F469}\u{200D}\u{1F467} e\u{301}\tx"  // joined emoji, a separate accent mark, a tab
        let evs = try EventPlanner.plan(.type(text: whole), mapping: nil, held: &held).compactMap(\.text)
        #expect(evs.joined() == whole && evs.allSatisfy { !$0.hasPrefix("\u{200D}") && !$0.hasPrefix("\u{301}") })
        #expect(try typed(String(repeating: "x", count: 5000)).count == 5000)
        let chat = try EventPlanner.planChatType("a\r\nb", held: &held)  // one shift+return, not two
        #expect(chat.map(\.describe).filter { $0.contains("return") }.count == 2 && chat.compactMap(\.text) == ["a", "b"])
    }

    @Test func scrollDirection() throws {
        var held = HeldState()
        let m = Mapping(shotW: 100, shotH: 100, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 100, heightPt: 100, scale: 1))
        let evs = try EventPlanner.plan(.scroll(x: 5, y: 5, dx: 0, dy: 120), mapping: m, held: &held)
        #expect(evs[1].dy == -3)
        let small = try EventPlanner.plan(.scroll(x: 5, y: 5, dx: 0, dy: -5), mapping: m, held: &held)
        #expect(small[1].dy == 1)
    }
}
