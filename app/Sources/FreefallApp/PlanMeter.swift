import FreefallClient
import FreefallCore
import Foundation

/// This week's use of the Claude plan, asked of `claude` in the background and shown next to the menu-bar icon.
/// It never shows an error: with no answer the last number stays for an hour, then nothing.
final class PlanMeter: ObservableObject {
    static let shared = PlanMeter()
    @Published private(set) var reading: PlanUse?
    private var asking = PlanUseAsking()
    private var timer: Timer?

    private var chosen: Bool { AppState.shared.provider == ClaudePlan.providerName }

    /// What to show now: only while the Claude plan is chosen, and only what is still true.
    func shown(now: Date = Date()) -> PlanUse? { chosen ? reading?.current(at: now) : nil }

    /// At launch and whenever the provider changes: ask at once and every 5 minutes while the Claude plan is chosen.
    func providerChanged() {
        timer?.invalidate()
        timer = nil
        guard chosen else { reading = nil; return }
        ask()
        timer = Timer.scheduledTimer(withTimeInterval: PlanUseAsking.every, repeats: true) { [weak self] _ in
            self?.objectWillChange.send()  // an hour-old number leaves the bar even when no answer comes
            self?.ask()
        }
        timer?.tolerance = 60
    }

    func taskEnded() {
        DispatchQueue.main.asyncAfter(deadline: .now() + PlanUseAsking.afterTask) { [weak self] in self?.ask(afterTask: true) }
    }

    static func endsTask(from old: BuddyState, to new: BuddyState) -> Bool {
        [.thinking, .working, .waiting, .paused].contains(old) && [.idle, .done, .error].contains(new)
    }

    /// Main thread. After a new sign-in an answer that fails drops the old account's number.
    func ask(afterTask: Bool = false, signIn: Bool = false) {
        guard chosen, asking.begin(now: Date(), afterTask: afterTask, signIn: signIn) else { return }
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let use = Self.fetch()
            DispatchQueue.main.async {
                guard let self else { return }
                if self.asking.end() { self.ask(signIn: true); return }  // signed in to another account meanwhile
                guard self.chosen else { return }  // switched off while the question ran
                if let use { self.reading = use } else if signIn { self.reading = nil }
            }
        }
    }

    /// One empty private folder for every question of this launch (so `claude` finds no project files); removed on quit.
    private static let scratch = NSTemporaryDirectory() + "freefall-use-" + UUID().uuidString

    static func removeScratch() { try? FileManager.default.removeItem(atPath: scratch) }

    private static func fetch() -> PlanUse? {
        guard let t = AppState.locate(ClaudePlan.tool) else { return nil }
        return PlanUse.fetch(env: t.env, binary: t.binary, home: t.home, nvmBins: t.nvmBins, now: Date()) { args, env, input in
            guard (try? FileManager.default.createDirectory(atPath: scratch, withIntermediateDirectories: true,
                                                            attributes: [.posixPermissions: 0o700])) != nil else { return nil }
            return AppState.runStatus(t.binary, arguments: args, classify: { ($0, $1) as (exit: Int32, output: String)? }, failed: nil,
                                      env: env, home: t.home, input: input, cwd: scratch)
        }
    }
}
