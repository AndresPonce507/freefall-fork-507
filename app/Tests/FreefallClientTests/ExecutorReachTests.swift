import AppKit
import Testing
@testable import FreefallClient
@testable import FreefallCore

// Fakes only: no Spotlight, no menu, no events (RecordingPoster), nothing on screen.
@Suite struct ExecutorReachTests {
    private func executor() -> Executor {
        let e = Executor(mode: .background, poster: RecordingPoster())
        e.frontmostPID = { 999_998 }
        return e
    }

    @Test func findFileAnswersWithTheHitsAndAGiveUpNoteOnTimeout() {
        let e = executor()
        e.reach.fileFind = { name in name == "invoice" ? ["/Users/me/invoice.pdf", "/Users/me/Documents/invoice 2.pdf"] : [] }
        let hit = e.execute(.findFile(name: "invoice"), mapping: nil)
        #expect(hit.ok && hit.observed["reply"] == "/Users/me/invoice.pdf\n/Users/me/Documents/invoice 2.pdf")
        #expect(e.execute(.findFile(name: "nothing"), mapping: nil).observed["reply"] == "no files found")

        let stuck = DispatchSemaphore(value: 0)
        e.reach.fileFind = { _ in stuck.wait(); return ["/Users/me/late.pdf"] }
        e.reach.deadline = 0.05
        let late = e.execute(.findFile(name: "invoice"), mapping: nil)
        stuck.signal()
        #expect(late.ok && late.observed["reply"] == "no files found (the search timed out)")
    }

    @Test func menuCountsOnlyPressedAsOkAndNeverClicks() {
        let e = executor()
        var asked: [String] = []
        let results: [String: MenuRunResult] = [
            "File > Export": .pressed(["File", "Export as PDF…"]), "File > Print": .disabled(["File", "Print…"]),
            "File > Nope": .notFound, "File > Save": .failed(["File", "Save"]),
        ]
        e.reach.menuRun = { (spec: String, _: NSRunningApplication?) in asked.append(spec); return results[spec] ?? .notFound }
        let ok = e.execute(.menuRun(spec: "File > Export"), mapping: nil)
        #expect(ok.ok && ok.via == "ax-press" && ok.observed["reply"] == "pressed File > Export as PDF…")
        for (spec, why) in [("File > Print", "File > Print… is disabled right now"), ("File > Nope", "no such menu item"),
                            ("File > Save", "could not press File > Save")] {
            let out = e.execute(.menuRun(spec: spec), mapping: nil)
            #expect(!out.ok && out.error == why)
        }
        #expect(asked.count == 4 && e.postedCount == 0)  // each asked once, and no click or key fell back
        e.mode = .dryRun
        #expect(e.execute(.menuRun(spec: "File > Export"), mapping: nil).via == "dry-run" && asked.count == 4)  // dry-run presses nothing
        e.mode = .guide
        #expect(!e.execute(.menuRun(spec: "File > Export"), mapping: nil).ok && asked.count == 4)  // Guide never acts
    }
}
