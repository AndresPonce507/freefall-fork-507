import AppKit
import FreefallCore

extension Executor {
    /// A document opens in its own app; a reveal shows it selected in Finder. Replaced with `performOpen` in tests.
    func openFile(_ target: OpenTarget, _ cfg: NSWorkspace.OpenConfiguration) -> String? {
        guard let path = target.file else { return "open_failed" }
        let url = URL(fileURLWithPath: path)
        if case .reveal = target {
            NSWorkspace.shared.activateFileViewerSelecting([url])
            return nil
        }
        let done = DispatchSemaphore(value: 0)
        var failed = false
        NSWorkspace.shared.open(url, configuration: cfg) { _, e in
            failed = e != nil
            done.signal()
        }
        return awaitLaunch(done) ?? (failed ? "open_failed" : nil)
    }

    /// A regular file that is neither a symlink nor a Finder alias (Launch Services follows both to their target).
    static func isPlainFile(_ path: String) -> Bool {
        let v = try? URL(fileURLWithPath: path).resourceValues(forKeys: [.isRegularFileKey, .isAliasFileKey])
        return v?.isRegularFile == true && v?.isAliasFile == false
    }

    func documentOpenerPID(_ path: String) -> pid_t? {
        NSWorkspace.shared.urlForApplication(toOpen: URL(fileURLWithPath: path)).flatMap { Bundle(url: $0)?.bundleIdentifier }
            .flatMap { Apps.find($0)?.processIdentifier }
    }
}
