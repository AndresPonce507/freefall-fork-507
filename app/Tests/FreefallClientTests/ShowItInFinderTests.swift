import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// "Open the newest download", then "show it in Finder". A fake workspace: nothing opens.
@Suite struct ShowItInFinderTests {
    @Test func revealItShowsTheFileJustOpened() {
        var opened: [OpenTarget] = []
        let e = Executor(mode: .background)
        e.resolveOpen = { name in
            name == "newest download" ? .document(path: "/Homes/me/Downloads/a.pdf") : name == "reveal /Homes/me/Downloads/a.pdf" ? .reveal(path: "/Homes/me/Downloads/a.pdf") : nil
        }
        e.performOpen = { target, _ in opened.append(target); return nil }
        e.openSleep = { _ in }
        e.openedPID = { _ in nil }
        #expect(e.execute(.open(target: "reveal it"), mapping: nil).error == "open_not_found")  // nothing opened yet
        _ = e.execute(.open(target: "newest download"), mapping: nil)
        _ = e.execute(.open(target: "reveal it"), mapping: nil)
        #expect(opened == [.document(path: "/Homes/me/Downloads/a.pdf"), .reveal(path: "/Homes/me/Downloads/a.pdf")])
    }

    @Test func aFinderAliasNamedLikeADocumentIsNotAPlainFile() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("alias-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let script = dir.appendingPathComponent("run.command"), alias = dir.appendingPathComponent("invoice.pdf"), plain = dir.appendingPathComponent("a.pdf")
        try "#!/bin/sh\n".write(to: script, atomically: true, encoding: .utf8)
        try "x".write(to: plain, atomically: true, encoding: .utf8)
        try URL.writeBookmarkData(script.bookmarkData(options: .suitableForBookmarkFile), to: alias)
        #expect(Executor.isPlainFile(plain.path))
        #expect(!Executor.isPlainFile(alias.path))
        let link = dir.appendingPathComponent("link.pdf")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: script)
        #expect(!Executor.isPlainFile(link.path) && !Executor.isPlainFile(dir.path) && !Executor.isPlainFile(dir.appendingPathComponent("none.pdf").path))
    }
}
