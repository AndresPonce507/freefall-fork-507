import Foundation

/// "Use my Claude plan": the brain plans through Claude Code, signed in with the
/// user's Claude plan. The CLI handling is shared with the other plans (PlanCLI).
public enum ClaudePlan {
    public static let providerName = "Claude plan"

    public static let explainer =
        "Plans with your Claude plan through Claude Code you signed in with. No API key; Freefall only runs Claude Code and never reads your Claude sign-in."

    public static let tool = PlanCLI.Tool(plan: "Claude", name: "Claude Code", command: "claude", envVar: "FREEFALL_CLAUDE_BIN",
                                          statusArguments: ["auth", "status", "--json"],
                                          signInHint: "Run claude in Terminal and sign in with your Claude plan.")

    /// `claude auth status --json` -> a category. The text itself is never kept.
    public static func classify(exitCode: Int32, output: String) -> PlanCLI.SignIn {
        if exitCode != 0 { return .signedOut }
        guard let data = output.data(using: .utf8),
              let status = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return .unknown }
        guard status["loggedIn"] as? Bool == true else { return .signedOut }
        let method = (status["authMethod"] as? String ?? "").lowercased()
        if method.contains("api") { return .apiKey }
        return method.contains("claude") ? .plan : .unknown
    }

    /// Freefall's own Claude sign-in, read from its own folder only: a plan name
    /// at most, never an email or a token.
    public enum OwnSignIn: Equatable, Sendable {
        case unchecked, plan(String), apiKey, none, refused

        public var usable: Bool { if case .plan = self { return true } else { return false } }

        /// The row's extra sentence; empty until the first check.
        public var note: String {
            let usual = "Using your usual Claude sign-in."
            switch self {
            case .unchecked: return ""
            case .plan(let name): return "Freefall's own Claude sign-in: \(name)."
            case .apiKey: return "Freefall's own sign-in uses an API key, not a Claude plan, so it is not used. \(usual)"
            case .none: return "\(usual) Press Sign in to give Freefall its own."
            case .refused: return "Freefall's sign-in folder is not private, is a shortcut, or has settings that could redirect Claude, so it is not used. \(usual)"
            }
        }
    }

    public static func folder(home: String) -> String { home + "/.freefall/claude" }

    private struct Refused: Error {}

    /// Freefall's own sign-in folder, by the engine's rule (claude_cli.config_dir): yours alone, no group or other bits,
    /// never a symlink, no `env` or `apiKeyHelper` in settings.json or settings.local.json. Only `create` (the sign-in)
    /// resets a wider folder to 0700. Nil when missing and `create` is false; throws when it must not be used.
    public static func prepareFolder(home: String, create: Bool, fm: FileManager = .default, me: UInt32 = getuid()) throws -> String? {
        let dir = folder(home: home)
        guard try realFolder(home + "/.freefall", create: create, fix: false, loose: 0o022, fm: fm, me: me),
              try realFolder(dir, create: create, fix: create, loose: 0o077, fm: fm, me: me) else { return nil }
        if redirectsClaude(dir, fm: fm) { throw Refused() }
        return dir
    }

    /// True for a real folder of this user (lstat, so a symlink is refused) without a `loose` bit; false when missing and not created.
    private static func realFolder(_ path: String, create: Bool, fix: Bool, loose: UInt16, fm: FileManager, me: UInt32) throws -> Bool {
        guard let a = try? fm.attributesOfItem(atPath: path) else {
            guard create else { return false }
            do { try fm.createDirectory(atPath: path, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700]) } catch { throw Refused() }
            return true
        }
        guard a[.type] as? FileAttributeType == .typeDirectory, (a[.ownerAccountID] as? NSNumber)?.uint32Value == me else { throw Refused() }
        if ((a[.posixPermissions] as? NSNumber)?.uint16Value ?? 0o777) & loose != 0 {
            guard fix else { throw Refused() }
            do { try fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: path) } catch { throw Refused() }
        }
        return true
    }

    /// A settings file in the folder whose `env` or `apiKeyHelper` could point Claude away from Anthropic (or one we cannot read).
    private static func redirectsClaude(_ dir: String, fm: FileManager) -> Bool {
        ["settings.json", "settings.local.json"].contains { name in
            guard (try? fm.attributesOfItem(atPath: dir + "/" + name)) != nil else { return false }
            guard let data = fm.contents(atPath: dir + "/" + name),
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return true }
            return json["env"] != nil || json["apiKeyHelper"] != nil
        }
    }

    /// Makes the private folder, then the line for Terminal. The caller opens Terminal; nothing runs here.
    public static func signIn(home: String, binary: String = "claude", fm: FileManager = .default) throws -> String {
        _ = try prepareFolder(home: home, create: true, fm: fm)
        return "CLAUDE_CONFIG_DIR=~/.freefall/claude \(shellWord(binary)) auth login"
    }

    private static func shellWord(_ s: String) -> String {
        s.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || "/._-".contains($0)) }
            ? s : "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'"
    }

    /// Like `classify`, for Freefall's own folder: a plan keeps only its name.
    public static func classifyOwn(exitCode: Int32, output: String) -> OwnSignIn {
        switch classify(exitCode: exitCode, output: output) {
        case .plan: return .plan(planName(output))
        case .apiKey: return .apiKey
        default: return .none
        }
    }

    /// "Max" from subscriptionType or planTier; anything but a short plain word (an email, say) is not shown.
    private static func planName(_ output: String) -> String {
        let status = (try? JSONSerialization.jsonObject(with: Data(output.utf8))) as? [String: Any]
        for key in ["subscriptionType", "planTier"] {
            guard let raw = status?[key] as? String, raw.count <= 24, !raw.isEmpty,
                  raw.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "_" || $0 == " ") }) else { continue }
            let text = raw.lowercased().replacingOccurrences(of: "_", with: " ")
            return text.prefix(1).uppercased() + text.dropFirst()
        }
        return "Claude plan"
    }

    /// Asks Freefall's own folder, and only it, whether it is signed in. `run` is the status command's runner.
    public static func checkOwn(env: [String: String], binary: String, home: String, nvmBins: [String], fm: FileManager = .default,
                                run: (_ arguments: [String], _ env: [String: String]) -> (exit: Int32, output: String)?) -> OwnSignIn {
        let dir: String?
        do { dir = try prepareFolder(home: home, create: false, fm: fm) } catch { return .refused }
        guard let dir else { return .none }
        var child = PlanCLI.childEnvironment(env, binary: binary, home: home, nvmBins: nvmBins)
        child["CLAUDE_CONFIG_DIR"] = dir
        guard let reply = run(tool.statusArguments, child) else { return .none }
        return classifyOwn(exitCode: reply.exit, output: reply.output)
    }
}
