import Foundation
import FreefallCore
import SwiftUI

/// The subscription plan offered in Settings and onboarding: the provider it
/// selects, the command-line tool it runs through, and where AppState keeps
/// its sign-in state.
struct PlanOption {
    let title: String
    let explainer: String
    let provider: String
    let tool: PlanCLI.Tool
    let signIn: ReferenceWritableKeyPath<AppState, PlanCLI.SignIn>
    let classify: (Int32, String) -> PlanCLI.SignIn
    var check: ((AppState) -> Void)?  // replaces the generic check (Claude also asks its own folder)
    var extra: ((AppState) -> AnyView)?  // one more line under the row
    /// The plans Settings and onboarding list: Freefall thinks with the Claude plan and nothing else.
    static let offered: [PlanOption] = [.claude]
}

/// Turning the plan on picks it; turning it off falls back to the Demo, which stays on this Mac.
extension AppState {
    func setPlan(_ plan: PlanOption, on: Bool) {
        let name = on ? plan.provider : "Demo"
        guard provider != name else { return }
        provider = name
        model = BrainLaunch.provider(named: name).defaultModel
        brainSettingsChanged()
    }

    /// The plan's tool, found only in trusted places, with the process environment, home and nvm folders it was found with.
    struct Located {
        let binary: String
        let env: [String: String]
        let home: String
        let nvmBins: [String]
    }

    static func locate(_ tool: PlanCLI.Tool) -> Located? {
        let env = ProcessInfo.processInfo.environment
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let nvm = (try? FileManager.default.contentsOfDirectory(atPath: home + "/.nvm/versions/node"))?
            .map { "\(home)/.nvm/versions/node/\($0)/bin" } ?? []
        return PlanCLI.find(tool, path: env["PATH"], home: home, explicit: env[tool.envVar], nvmBins: nvm,
                            isTrusted: { PlanCLI.trustedExecutable($0) })
            .map { Located(binary: $0, env: env, home: home, nvmBins: nvm) }
    }

    /// Look for the plan's tool and ask it whether it is signed in. Runs only its
    /// status command; its output becomes a category and is dropped.
    func checkPlan(_ plan: PlanOption) {
        if let custom = plan.check { return custom(self) }
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let result: PlanCLI.SignIn
            if let t = Self.locate(plan.tool) {
                result = Self.runStatus(t.binary, arguments: plan.tool.statusArguments, classify: plan.classify, failed: .unknown,
                                        env: PlanCLI.childEnvironment(t.env, binary: t.binary, home: t.home, nvmBins: t.nvmBins), home: t.home)
            } else {
                result = .missing
            }
            DispatchQueue.main.async { self?[keyPath: plan.signIn] = result }
        }
    }

    static func runStatus<R>(_ binary: String, arguments: [String], classify: (Int32, String) -> R, failed: R,
                             env: [String: String], home: String, input: String? = nil, cwd: String? = nil) -> R {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: binary)
        p.arguments = arguments
        p.environment = env  // trimmed: no keys, trusted PATH folders only
        p.currentDirectoryURL = URL(fileURLWithPath: cwd ?? home)
        let out = Pipe()
        p.standardOutput = out
        p.standardError = out
        let stdin = Pipe()
        p.standardInput = input == nil ? FileHandle.nullDevice : stdin
        do { try p.run() } catch { return failed }
        if let input {  // one line, then closed
            try? stdin.fileHandleForWriting.write(contentsOf: Data((input + "\n").utf8))
            try? stdin.fileHandleForWriting.close()
        }
        let read = Pipe.Reader(out.fileHandleForReading)  // read while it runs, so a long answer cannot block it
        if read.done.wait(timeout: .now() + 10) == .timedOut { p.terminate(); return failed }
        p.waitUntilExit()
        return classify(p.terminationStatus, String(decoding: read.data, as: UTF8.self))
    }
}

extension Pipe {
    /// Collects a pipe's output on a background thread; `done` is signalled at its end.
    final class Reader: @unchecked Sendable {
        var data = Data()
        let done = DispatchSemaphore(value: 0)
        init(_ handle: FileHandle) { DispatchQueue.global(qos: .utility).async { self.data = handle.readDataToEndOfFile(); self.done.signal() } }
    }
}

/// The option row for a plan: toggle, one-line explanation, detected state.
struct PlanRow: View {
    @ObservedObject var state: AppState
    let plan: PlanOption

    var body: some View {
        let signIn = state[keyPath: plan.signIn]
        VStack(alignment: .leading, spacing: 4) {
            Toggle(isOn: Binding(get: { state.provider == plan.provider }, set: { state.setPlan(plan, on: $0) })) {
                Text(plan.title)
            }
            .disabled(state.provider != plan.provider && !signIn.usable)
            .accessibilityHint(plan.explainer)
            Text(plan.explainer).font(T.callout).foregroundStyle(P.ink2)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 6) {
                Image(systemName: signIn.usable ? "checkmark.circle.fill" : "info.circle")
                    .foregroundStyle(signIn.usable ? P.landed : P.ink3).font(.system(size: 11))
                Text(signIn.summary(plan.tool)).font(T.caption).foregroundStyle(P.ink3)
                Button("Check again") { state.checkPlan(plan) }.buttonStyle(LinkButton())
            }
            plan.extra?(state)
        }
        .onAppear { if Self.checksOnAppear(plan, signIn: signIn) { state.checkPlan(plan) } }
    }

    /// A row with its own check (Claude's folder) re-asks every time, so a folder that went stale stops showing as in use.
    static func checksOnAppear(_ plan: PlanOption, signIn: PlanCLI.SignIn) -> Bool { signIn == .unchecked || plan.check != nil }
}
