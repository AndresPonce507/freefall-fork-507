import Foundation
import Testing
@testable import FreefallCore

/// `open "<file>"`: a plain document under the home folder opens, or shows in Finder; nothing that could run code.
@Suite struct OpenDocumentTests {
    let home = "/Homes/me"

    func resolve(_ name: String, newest: @escaping (String) -> String? = { _ in nil }) -> OpenTarget? {
        OpenTarget.resolve(name, home: home, isFolder: { _ in false }, list: { _ in [] }, isFile: { _ in true }, newest: newest)
    }

    @Test func opensOnlyPlainDocumentsInsideHome() {
        #expect(resolve("~/Downloads/Invoice.PDF") == .document(path: "/Homes/me/Downloads/Invoice.PDF"))
        #expect(resolve("/Homes/me/Pictures/a.png") == .document(path: "/Homes/me/Pictures/a.png"))
        for bad in ["x.py", "x.app", "x.pkg", "x.webloc", "x.inetloc", "x.docm", "x.sh", "x.dmg", "x.mobileconfig", "x", "x.pdf.py", ".x.pdf"] {
            #expect(resolve("~/Downloads/" + bad) == nil, "\(bad) must not open")
        }
        for bad in ["/etc/a.pdf", "~/Library/Mail/a.pdf", "~/.ssh/a.pdf", "~/Downloads/../../a.pdf", "~/Downloads/a\nb.pdf", "/Homes/me2/a.pdf"] {
            #expect(resolve(bad) == nil, "\(bad) must not open")
        }
        #expect(OpenTarget.resolve("~/Downloads/a.pdf", home: home, isFolder: { _ in false }, list: { _ in [] }, isFile: { _ in false }) == nil)  // a link, folder or package
    }

    @Test func newestAndRevealGoThroughTheSameRules() {
        var asked: [String] = []
        let found = { (kind: String) -> String? in asked.append(kind); return "/Homes/me/Downloads/a.pdf" }
        #expect(resolve("newest download", newest: found) == .document(path: "/Homes/me/Downloads/a.pdf"))
        #expect(resolve("reveal newest pdf", newest: found) == .reveal(path: "/Homes/me/Downloads/a.pdf"))
        #expect(resolve("reveal ~/Downloads/a.pdf") == .reveal(path: "/Homes/me/Downloads/a.pdf"))
        #expect(asked == ["download", "pdf"])
        #expect(resolve("newest download", newest: { _ in "/Homes/me/Downloads/run.command" }) == nil)
        #expect(resolve("reveal ~/Downloads/x.py") == nil && resolve("reveal newest app", newest: { _ in "/Homes/me/a.app" }) == nil)
    }
}
