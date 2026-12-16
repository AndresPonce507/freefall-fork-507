import AppKit
import Foundation
import FreefallCore

/// What `find file` and `menu` call out to; replaceable in tests.
struct ReachEnv {
    var fileFind: (String) -> [String] = { FileFind.find($0) }
    var menuRun: (String, NSRunningApplication?) -> MenuRunResult = { MenuRun.run($0, app: $1) }
    var deadline: TimeInterval = 2
    var media = MediaEnv()
}

private final class Hits: @unchecked Sendable { var paths: [String] = [] }

extension Executor {
    /// `find file "name"`, `menu "A > B"`, `select "text"` and the Mac's own keys (volume, music, screenshot, desktop); nil for any other command. Neither posts an event or falls back to a click.
    func runReach(_ cmd: Command) -> ExecOutcome? {
        switch cmd {
        case .findFile(let name): return findFile(name)
        case .menuRun(let spec): return menu(spec)
        case .selectText(let text, let last): return selectInFocus(text, last: last)
        case .press(let keys): return systemPress(keys)
        default: return nil
        }
    }

    /// Spotlight runs off this queue and is waited for `deadline` seconds; a late answer is dropped.
    private func findFile(_ name: String) -> ExecOutcome {
        let hits = Hits(), done = DispatchSemaphore(value: 0), search = reach.fileFind
        DispatchQueue.global().async { hits.paths = search(name); done.signal() }
        let finished = done.wait(timeout: .now() + reach.deadline) == .success
        let reply = !finished ? "no files found (the search timed out)" : hits.paths.isEmpty ? "no files found" : hits.paths.joined(separator: "\n")
        return ExecOutcome(ok: true, via: "noop", postedAt: clock.now(), observed: ["reply": reply])
    }

    /// Only a press counts as done: a missing, disabled or failed item ends the step with its message.
    private func menu(_ spec: String) -> ExecOutcome {
        if mode == .dryRun { return ExecOutcome(ok: true, via: "dry-run", postedAt: clock.now()) }
        let result = reach.menuRun(spec, targetPID(at: nil).flatMap { NSRunningApplication(processIdentifier: $0) })
        guard case .pressed = result else { return ExecOutcome(ok: false, error: result.message, via: "none") }
        return ExecOutcome(ok: true, via: "ax-press", postedAt: clock.now(), observed: ["reply": result.message])
    }
}
