import AppKit
import FreefallCore
import SwiftUI

/// "Use my Claude plan" for Settings and onboarding: Claude Code, signed in with a Claude plan.
/// Freefall asks its own sign-in folder first (a plan name is all it keeps) and falls back to the usual sign-in.
extension PlanOption {
    static let claude = PlanOption(title: "Use my Claude plan", explainer: ClaudePlan.explainer,
                                   provider: ClaudePlan.providerName, tool: ClaudePlan.tool,
                                   signIn: \.claudeSignIn, classify: ClaudePlan.classify,
                                   check: { $0.checkClaude() }, extra: { AnyView(ClaudeOwnLine(state: $0)) })
}

/// What Freefall's own Claude sign-in last said, for the row.
final class ClaudeOwn: ObservableObject {
    static let shared = ClaudeOwn()
    @Published var value: ClaudePlan.OwnSignIn = .unchecked
}

extension AppState {
    func checkClaude() {
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let t = Self.locate(ClaudePlan.tool) else {
                DispatchQueue.main.async { self?.claudeSignIn = .missing; ClaudeOwn.shared.value = .none }
                return
            }
            let own = ClaudePlan.checkOwn(env: t.env, binary: t.binary, home: t.home, nvmBins: t.nvmBins) { args, env in
                Self.runStatus(t.binary, arguments: args, classify: { ($0, $1) as (exit: Int32, output: String)? }, failed: nil, env: env, home: t.home)
            }
            let usual = own.usable ? .plan : Self.runStatus(
                t.binary, arguments: ClaudePlan.tool.statusArguments, classify: ClaudePlan.classify, failed: .unknown,
                env: PlanCLI.childEnvironment(t.env, binary: t.binary, home: t.home, nvmBins: t.nvmBins), home: t.home)
            DispatchQueue.main.async { ClaudeOwn.shared.value = own; self?.claudeSignIn = usual; PlanMeter.shared.ask(signIn: true) }
        }
    }

    /// Opens Terminal on `claude auth login` for Freefall's own folder. Nothing is typed for him and nothing runs here.
    func signInClaude() {
        DispatchQueue.global(qos: .userInitiated).async {
            guard let t = Self.locate(ClaudePlan.tool),
                  let line = try? ClaudePlan.signIn(home: t.home, binary: t.binary),
                  let terminal = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.Terminal") else {
                DispatchQueue.main.async { ClaudeOwn.shared.value = .refused }
                return
            }
            let script = URL(fileURLWithPath: t.home + "/.freefall/claude-sign-in.command")
            FileManager.default.createFile(atPath: script.path, contents: Data("#!/bin/zsh\n\(line)\n".utf8), attributes: [.posixPermissions: 0o700])
            NSWorkspace.shared.open([script], withApplicationAt: terminal, configuration: NSWorkspace.OpenConfiguration())
        }
    }
}

private struct ClaudeOwnLine: View {
    @ObservedObject var state: AppState
    @ObservedObject private var own = ClaudeOwn.shared

    var body: some View {
        if own.value != .unchecked {
            HStack(spacing: 6) {
                Text(own.value.note).font(T.caption).foregroundStyle(P.ink3)
                if !own.value.usable && state.claudeSignIn != .missing {
                    Button("Sign in") { state.signInClaude() }.buttonStyle(LinkButton())
                }
            }
        }
    }
}
