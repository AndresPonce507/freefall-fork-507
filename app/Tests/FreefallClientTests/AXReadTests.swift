import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

@Suite struct AXReadTests {
    typealias Reading = AXReading<Int>
    let mapping = Mapping(shotW: 1000, shotH: 500, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 500, heightPt: 250, scale: 2))
    let screen = CGRect(x: 0, y: 0, width: 500, height: 250)

    func point(_ x: Double, _ y: Double) -> Any {
        var p = CGPoint(x: x, y: y)
        return AXValueCreate(.cgPoint, &p)!
    }

    func size(_ w: Double, _ h: Double) -> Any {
        var s = CGSize(width: w, height: h)
        return AXValueCreate(.cgSize, &s)!
    }

    func axError() -> Any {
        var e = AXError.cannotComplete
        return AXValueCreate(.axError, &e)!
    }

    func values(_ d: [AXSlot: Any]) -> [Any?] { AXSlot.allCases.map { d[$0] } }

    func reading(_ d: [AXSlot: Any]) -> Reading { Reading(values: values(d), node: { $0 as? Int }) }

    func node(_ role: String, _ title: String, at x: Double, children: [Int] = [], subrole: String = "") -> [Any?] {
        values([.role: role, .subrole: subrole, .title: title, .position: point(x, 10),
                .size: size(40, 20), .children: children])
    }

    func window(_ children: [Int]) -> [Any?] {
        values([.role: "AXWindow", .position: point(0, 0), .size: size(500, 250), .children: children])
    }

    func walk(_ tree: [Int: [Any?]], limit: Double, tick: Double, visited: ((Int) -> Void)? = nil) -> (items: [String], truncated: Bool) {
        var t = 0.0
        return AXWalk.run(roots: [0], limits: AXWalkLimits(limit: 300, maxNodes: 4000, seconds: limit, screen: screen),
                          now: { t += tick; return t },
                          read: { n in visited?(n); return tree[n].map { Reading(values: $0, node: { $0 as? Int }) } },
                          list: { r, _ in r.role == "AXWindow" ? nil : r.title })
    }

    @Test func batchAnswerBecomesTheRightElement() {
        let r = reading([.role: "AXButton", .title: "Send", .label: axError(), .identifier: "send-btn",
                         .value: NSNumber(value: 1), .position: point(100, 50),
                         .size: size(80, 20), .enabled: false, .children: [7, 8]])
        #expect(AXSearch.info(from: r, mapping: mapping)
            == AXElementInfo(role: "AXButton", title: "Send", id: "send-btn", value: "1", x: 200, y: 100, w: 160, h: 40))
        #expect(r.children == [7, 8] && !r.enabled)
    }

    @Test func passwordFieldAndItsChildrenAreSkipped() {
        let tree: [Int: [Any?]] = [
            0: window([1, 2]),
            1: node("AXTextField", "Password", at: 10, children: [3], subrole: "AXSecureTextField"),
            2: node("AXButton", "OK", at: 60),
            3: node("AXStaticText", "hunter2", at: 10),
        ]
        var visited: [Int] = []
        let out = walk(tree, limit: 100, tick: 0.001) { visited.append($0) }
        #expect(out.items == ["OK"] && !out.truncated)
        #expect(!visited.contains(3))
    }

    @Test func timeLimitReturnsAPartialListMarkedTruncated() {
        var tree: [Int: [Any?]] = [0: window(Array(1...51))]
        for i in 1...50 { tree[i] = node("AXButton", "b\(i)", at: 10) }
        tree[51] = node("AXButton", "far", at: 900)  // off the screen
        let cut = walk(tree, limit: 0.15, tick: 0.05)
        #expect(cut.items == ["b1"] && cut.truncated)
        let all = walk(tree, limit: 100, tick: 0.001)
        #expect(all.items == (1...50).map { "b\($0)" } && !all.truncated)
    }

    @Test func appKindsAreToldApart() {
        #expect(WebAccessibility.kind(bundleID: "com.tinyspeck.slackmacgap", frameworks: ["Electron Framework.framework"]) == .electron)
        #expect(WebAccessibility.kind(bundleID: "com.google.Chrome", frameworks: ["Google Chrome Framework.framework"]) == .chromium)
        #expect(WebAccessibility.kind(bundleID: "com.apple.Notes", frameworks: []) == .native)
        #expect(WebAccessibility.attribute(for: .electron) == "AXManualAccessibility")
        #expect(WebAccessibility.attribute(for: .chromium) == "AXEnhancedUserInterface")
        #expect(WebAccessibility.attribute(for: .native) == nil)
    }

    @Test func aTabButtonIsListedAsATabAndKeepsThatForTheStaleCheck() {
        let r = reading([.role: "AXRadioButton", .subrole: "AXTabButton", .title: "Roast Fish - YouTube", .position: point(10, 10), .size: size(100, 20)])
        #expect(AXSearch.info(from: r, mapping: mapping)?.role == "AXTab")
        #expect(ElementReader.snapshot(r, pid: 1)?.role == "AXTab")
        #expect(AXSearch.info(from: reading([.role: "AXRadioButton", .title: "Small", .position: point(10, 10), .size: size(40, 20)]), mapping: mapping)?.role == "AXRadioButton")
    }
}
