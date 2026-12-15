import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// The element list holds only what he sees: a fake app (integers for nodes), nothing on the screen.
@Suite struct VisibleTests {
    typealias Reading = AXReading<Int>
    let screen = CGRect(x: 0, y: 0, width: 500, height: 250)
    let window = CGRect(x: -100, y: 0, width: 400, height: 250)  // partly off the display
    let mapping = Mapping(shotW: 500, shotH: 250, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 500, heightPt: 250, scale: 1))

    func node(_ role: String, _ title: String, _ f: CGRect, children: [Int] = []) -> Reading {
        var p = f.origin, s = f.size
        var values: [AXSlot: Any] = [.role: role, .title: title, .children: children,
                                     .position: AXValueCreate(.cgPoint, &p)!, .size: AXValueCreate(.cgSize, &s)!]
        values[.enabled] = true
        return Reading(values: AXSlot.allCases.map { values[$0] }, node: { $0 as? Int })
    }

    /// The titles listed with the part of each he sees.
    func walk(_ tree: [Int: Reading], stack: [StackWindow] = [], pid: Int32 = 42, windows: [CGRect] = [], enough: Int = .max) -> [String: CGRect] {
        let limits = AXWalkLimits(limit: 300, maxNodes: 4000, seconds: 100, screen: screen, stack: stack, pid: pid, windows: windows, enoughMain: enough)
        let (items, _) = AXWalk.run(roots: [0], limits: limits, now: { 0 }, read: { tree[$0] },
                                    list: { r, _ in AXSearch.info(from: r, mapping: mapping).map { ($0.title ?? "", CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h)) } })
        return Dictionary(uniqueKeysWithValues: items)
    }

    @Test func aRowScrolledOutIsLeftOutAndAHalfVisibleOneKeepsItsVisiblePart() {
        let list = CGRect(x: 0, y: 50, width: 300, height: 100)
        let inner = CGRect(x: 0, y: 60, width: 300, height: 40)  // a scroll area inside the scroll area
        let tree: [Int: Reading] = [
            0: node("AXWindow", "", window, children: [1, 9, 10, 13, 14]),
            1: node("AXScrollArea", "", list, children: [2, 3, 4, 5, 6, 7]),
            2: node("AXRow", "above", CGRect(x: 0, y: 20, width: 300, height: 20)),
            3: node("AXRow", "edge", CGRect(x: 0, y: 40, width: 300, height: 30)),
            4: node("AXRow", "inside", CGRect(x: 0, y: 100, width: 300, height: 20)),
            5: node("AXRow", "below", CGRect(x: 0, y: 160, width: 300, height: 20)),
            6: node("AXScrollArea", "", inner, children: [8]),
            7: node("AXRow", "nosize", CGRect(x: 10, y: 100, width: 0, height: 0)),
            8: node("AXRow", "inner-out", CGRect(x: 0, y: 120, width: 300, height: 20)),  // inside the list, outside the inner one
            9: node("AXButton", "outside-window", CGRect(x: 350, y: 100, width: 40, height: 20)),  // past the window, on the display
            10: node("AXPopover", "", CGRect(x: 280, y: 160, width: 150, height: 60), children: [12]),
            12: node("AXButton", "in-popover", CGRect(x: 350, y: 170, width: 40, height: 20)),
            13: node("AXButton", "edge-left", CGRect(x: -20, y: 10, width: 40, height: 20)),
            14: node("AXButton", "past-left", CGRect(x: -80, y: 10, width: 40, height: 20)),
        ]
        let seen = walk(tree)
        #expect(seen["edge"] == CGRect(x: 0, y: 50, width: 300, height: 20) && seen["edge-left"] == CGRect(x: 0, y: 10, width: 20, height: 20))
        #expect(Set(seen.keys) == ["edge", "inside", "in-popover", "edge-left"])
    }

    @Test func anElementWhoseMiddleAnotherWindowCoversIsLeftOutAndOneCoveredInTheMiddleOnlyKeepsThePartBesideIt() {
        let tree: [Int: Reading] = [
            0: node("AXWindow", "", window, children: [1, 2, 3, 4]),
            1: node("AXButton", "free", CGRect(x: 10, y: 10, width: 40, height: 20)),
            2: node("AXButton", "under-other-app", CGRect(x: 200, y: 10, width: 40, height: 20)),
            3: node("AXButton", "under-own-window", CGRect(x: 10, y: 150, width: 40, height: 20)),
            4: node("AXTextField", "middle-covered", CGRect(x: 140, y: 10, width: 120, height: 20)),
        ]
        let own = CGRect(x: 0, y: 140, width: 100, height: 60)
        let stack = [StackWindow(rect: CGRect(x: 190, y: 0, width: 110, height: 100), pid: 99), StackWindow(rect: own, pid: 42), StackWindow(rect: window, pid: 42)]
        let seen = walk(tree, stack: stack, windows: [own, window])
        #expect(Set(seen.keys) == ["free", "middle-covered"] && seen["middle-covered"] == CGRect(x: 140, y: 10, width: 60, height: 10))
        #expect(Set(walk(tree).keys) == ["free", "under-other-app", "under-own-window", "middle-covered"])
        #expect(Set(walk(tree, enough: 1).keys) == ["free"])  // enough of the main part: the walk stops
    }

    /// Full screen: the toolbar is a window of the same app above the main one, yet not one of its AX windows; a sandboxed
    /// app's Save sheet is a window of the Open and Save panel service, and covers what is under it.
    @Test func theToolbarOfAFullScreenAppAndTheButtonsOfASaveDialogAnotherProcessDrawsStayInTheList() {
        let sheet = CGRect(x: 50, y: 60, width: 200, height: 100)
        let tree: [Int: Reading] = [
            0: node("AXWindow", "", window, children: [1, 2, 3]),
            1: node("AXButton", "Back", CGRect(x: 10, y: 10, width: 40, height: 20)),
            2: node("AXButton", "under-sheet", CGRect(x: 60, y: 70, width: 40, height: 20)),
            3: node("AXSheet", "", sheet, children: [4]),
            4: node("AXButton", "Save", CGRect(x: 180, y: 120, width: 50, height: 20)),
        ]
        let stack = [StackWindow(rect: sheet, pid: 77), StackWindow(rect: CGRect(x: -100, y: 0, width: 400, height: 40), pid: 42), StackWindow(rect: window, pid: 42)]
        #expect(Set(walk(tree, stack: stack, windows: [window]).keys) == ["Back", "Save"])
    }

    @Test func tooManyKeepsTheMainPartOfTheWindowOverToolbarsAndSidebars() {
        let w = CGRect(x: 0, y: 0, width: 1000, height: 800)
        let main = ElementVisibility.mainPart(of: w)
        #expect(!main.contains(CGPoint(x: 500, y: 40)) && !main.contains(CGPoint(x: 100, y: 400)) && main.contains(CGPoint(x: 600, y: 400)))
        func entry(_ i: Int, _ x: Int, _ y: Int) -> ElementEntry<Int> {
            ElementEntry(info: AXElementInfo(role: "AXButton", title: "b\(i)", x: x, y: y, w: 10, h: 10), actionable: true,
                         snapshot: ElementSnapshot(role: "AXButton", name: "b\(i)", frame: [0, 0, 10, 10], enabled: true, pid: 1), ref: i,
                         inMain: main.contains(CGPoint(x: x, y: y)))
        }
        let toolbar = (0..<3).map { entry($0, 300 + $0 * 20, 30) }
        let content = (3..<6).map { entry($0, 600 + $0 * 20, 400) }
        let (out, cut) = ElementOrdering.numbered(toolbar + content, limit: 3)
        #expect(out.map(\.ref) == [3, 4, 5] && out.map(\.info.n) == [1, 2, 3] && cut)
    }

    @Test func theTitleOfTheFrontWindowGoesOutWithTheListAtMostTwoHundredCharacters() throws {
        let long = String(repeating: "é", count: 300)
        let sent = AXElements(table: "e1", frameSeq: 1, frame: [10, 10], elements: [], app: "Safari", title: "  " + long + "\n")
        let json = try Envelope(type: EventType.axElements, ts: 0, data: JSONValue.from(sent)).encoded()
        #expect(sent.title?.unicodeScalars.count == 200 && json.contains(#""title":""#))
        #expect(AXElements(table: "e1", frameSeq: 1, frame: [10, 10], elements: [], title: " \n").title == nil)
    }
}
