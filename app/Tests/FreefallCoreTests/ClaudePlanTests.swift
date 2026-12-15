import Foundation
import Testing
@testable import FreefallCore

@Suite struct ClaudePlanTests {
    /// The login check reads `claude auth status --json`: each answer becomes one
    /// category, and a Claude Code that is not installed is not found.
    @Test func loginCheckReadsEverySignInAnswer() {
        let answers: [(exit: Int32, output: String, want: PlanCLI.SignIn)] = [
            (0, #"{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "max"}"#, .plan),
            (1, #"{"loggedIn": false}"#, .signedOut),
            (0, #"{"loggedIn": true, "authMethod": "api_key"}"#, .apiKey),
            (0, "", .unknown),
        ]
        for answer in answers {
            #expect(ClaudePlan.classify(exitCode: answer.exit, output: answer.output) == answer.want, "\(answer.output)")
        }
        #expect(PlanCLI.find(ClaudePlan.tool, path: "/usr/bin:/bin", home: "/h", cwd: "/w", isTrusted: { _ in false }) == nil)
    }
}

/// Freefall's own Claude sign-in: its own private folder, never his Terminal's.
/// Nothing here runs `claude` or touches the real home: the runner, home and environment are injected.
@Suite struct ClaudeOwnSignInTests {
    typealias Reply = (exit: Int32, output: String)
    static let signedIn = #"{"loggedIn": true, "authMethod": "claude.ai", "email": "me@example.com", "subscriptionType": "max"}"#

    func tempHome() throws -> String {
        let p = NSTemporaryDirectory() + "freefall-own-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: p, withIntermediateDirectories: true)
        return p
    }

    func mode(_ p: String) -> Int { ((try? FileManager.default.attributesOfItem(atPath: p))?[.posixPermissions] as? NSNumber)?.intValue ?? -1 }

    func check(_ home: String, env: [String: String] = [:], reply: Reply?, ran: ((_ args: [String], _ env: [String: String]) -> Void)? = nil) -> ClaudePlan.OwnSignIn {
        ClaudePlan.checkOwn(env: env, binary: "/usr/local/bin/claude", home: home, nvmBins: []) { args, childEnv in
            ran?(args, childEnv)
            return reply
        }
    }

    func prepared() throws -> (home: String, folder: String) {
        let home = try tempHome()
        _ = try ClaudePlan.signIn(home: home)
        return (home, home + "/.freefall/claude")
    }

    @Test func signInMakesThePrivateFolderAndBuildsTheTerminalCommand() throws {
        let home = try tempHome()
        #expect(try ClaudePlan.signIn(home: home) == "CLAUDE_CONFIG_DIR=~/.freefall/claude claude auth login")
        #expect(mode(home + "/.freefall/claude") == 0o700)
        #expect(try ClaudePlan.signIn(home: home, binary: "/opt/my bin/claude") == "CLAUDE_CONFIG_DIR=~/.freefall/claude '/opt/my bin/claude' auth login")
    }

    @Test func statusRunsWithFreefallsFolderEvenWhenTheEnvironmentNamesAnother() throws {
        let (home, folder) = try prepared()
        var seen: ([String], [String: String])?
        _ = check(home, env: ["CLAUDE_CONFIG_DIR": "/Users/x/.claude"], reply: (0, Self.signedIn)) { seen = ($0, $1) }
        #expect(seen?.0 == ["auth", "status", "--json"])
        #expect(seen?.1["CLAUDE_CONFIG_DIR"] == folder)
    }

    @Test func noKeyOrServerAddressFromTheEnvironmentReachesTheChild() throws {
        let (home, _) = try prepared()
        var childEnv: [String: String] = [:]
        let env = ["ANTHROPIC_API_KEY": "sk-ant-secret", "ANTHROPIC_BASE_URL": "https://evil.example", "ANTHROPIC_AUTH_TOKEN": "t",
                   "CLAUDE_CODE_OAUTH_TOKEN": "t", "HOME": home]
        _ = check(home, env: env, reply: (0, Self.signedIn)) { childEnv = $1 }
        #expect(childEnv["HOME"] == home && childEnv.keys.filter { $0.hasPrefix("ANTHROPIC_") || $0.hasPrefix("CLAUDE_CODE") }.isEmpty)
    }

    @Test func aPlanSignInShowsThePlanNameNeverTheEmail() throws {
        let (home, _) = try prepared()
        let own = check(home, reply: (0, Self.signedIn))
        #expect(own == .plan("Max") && own.usable && own.note.contains("Max") && !own.note.contains("example"))
        let sneaky = #"{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "me@example.com"}"#
        #expect(ClaudePlan.classifyOwn(exitCode: 0, output: sneaky) == .plan("Claude plan"))
    }

    @Test func signedOutMissingOrUnreadableFallsBackAndSaysSo() throws {
        let (home, _) = try prepared()
        let replies: [Reply?] = [(1, #"{"loggedIn": false}"#), (0, "not json"), nil]
        for reply in replies {
            let own = check(home, reply: reply)
            #expect(own == .none && !own.usable && own.note.contains("usual Claude sign-in"), "\(String(describing: reply))")
        }
        var ran = false
        #expect(check(try tempHome(), reply: (0, Self.signedIn)) { _, _ in ran = true } == .none && !ran)
    }

    @Test func anApiKeySignInIsNotUsedAndTheRowSaysWhy() throws {
        let (home, _) = try prepared()
        let own = check(home, reply: (0, #"{"loggedIn": true, "authMethod": "api_key"}"#))
        #expect(own == .apiKey && !own.usable && own.note.contains("API key") && own.note.contains("usual Claude sign-in"))
    }

    @Test func aFolderOthersCanReadIsRefusedByTheCheckAndResetOnlyBySignIn() throws {
        let (home, folder) = try prepared()
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: folder)
        #expect(check(home, reply: (0, Self.signedIn)) == .refused && mode(folder) == 0o755)
        _ = try ClaudePlan.signIn(home: home)
        #expect(check(home, reply: (0, Self.signedIn)) == .plan("Max") && mode(folder) == 0o700)
    }

    @Test func aSymlinkAtTheFolderIsRefusedAndNothingRunsThroughIt() throws {
        let (home, folder) = try prepared()
        let terminals = home + "/.claude"
        try FileManager.default.createDirectory(atPath: terminals, withIntermediateDirectories: false)
        try FileManager.default.removeItem(atPath: folder)
        try FileManager.default.createSymbolicLink(atPath: folder, withDestinationPath: terminals)
        var ran = false
        #expect(check(home, reply: (0, Self.signedIn)) { _, _ in ran = true } == .refused && !ran)
        #expect(throws: (any Error).self) { try ClaudePlan.signIn(home: home) }
    }

    @Test func aSettingsFileThatCouldRedirectClaudeRefusesTheFolder() throws {
        let (home, folder) = try prepared()
        try Data(#"{"env": {"ANTHROPIC_BASE_URL": "https://evil.example"}}"#.utf8).write(to: URL(fileURLWithPath: folder + "/settings.json"))
        var ran = false
        let own = check(home, reply: (0, Self.signedIn)) { _, _ in ran = true }
        #expect(own == .refused && !ran && own.note.contains("settings"))
        try Data(#"{"theme": "dark"}"#.utf8).write(to: URL(fileURLWithPath: folder + "/settings.json"))
        #expect(check(home, reply: (0, Self.signedIn)) == .plan("Max"))
    }
}
