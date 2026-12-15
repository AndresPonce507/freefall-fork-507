import Foundation
import Testing
@testable import FreefallCore

@Suite struct PlanCLITests {
    @Test func findsClaudeInUsualFoldersThenAbsolutePathOnly() {
        let home = "/h"
        let tool = ClaudePlan.tool
        let present: Set<String> = ["/h/.local/bin/claude"]
        #expect(PlanCLI.find(tool, path: "/usr/bin:/bin", home: home, cwd: "/w", isTrusted: present.contains) == "/h/.local/bin/claude")
        #expect(PlanCLI.find(tool, path: "/opt/x", home: home, cwd: "/w", isTrusted: { $0 == "/opt/x/claude" }) == "/opt/x/claude")
        #expect(PlanCLI.find(tool, path: nil, home: home, cwd: "/w", isTrusted: { _ in false }) == nil)
        let nvm = ["/h/.nvm/versions/node/v20.0.0/bin", "/h/.nvm/versions/node/v24.1.0/bin"]
        #expect(PlanCLI.find(tool, path: "", home: home, nvmBins: nvm, cwd: "/w", isTrusted: { $0.hasPrefix("/h/.nvm") }) ==
                "/h/.nvm/versions/node/v24.1.0/bin/claude")
        // An earlier PATH folder does not shadow a usual install.
        #expect(PlanCLI.find(tool, path: "/early", home: home, cwd: "/w",
                             isTrusted: { $0 == "/early/claude" || $0 == "/h/.local/bin/claude" }) == "/h/.local/bin/claude")
        // An explicit path is the only one tried.
        #expect(PlanCLI.find(tool, path: "/opt/x", home: home, explicit: "/custom/claude", cwd: "/w",
                             isTrusted: { $0 == "/opt/x/claude" }) == nil)
    }

    @Test func relativeEmptyAndCurrentFolderPathEntriesNeverRun() {
        var asked: [String] = []
        let yes: (String) -> Bool = { asked.append($0); return !$0.hasPrefix("/h/") }
        for path in [".", "", ":", "./", "bin", "::bin:.", "/w", "/w/", "/w/."] {
            asked = []
            #expect(PlanCLI.find(ClaudePlan.tool, path: path, home: "/h", cwd: "/w", isTrusted: { p in yes(p) && false }) == nil)
            #expect(asked.allSatisfy { $0.hasPrefix("/") && !$0.hasPrefix("/w/") }, "\(path): \(asked)")
        }
        #expect(PlanCLI.pathDirectories(".:/usr/bin::bin:/w:/opt/x", cwd: "/w") == ["/usr/bin", "/opt/x"])
        #expect(PlanCLI.find(ClaudePlan.tool, path: nil, home: "/h", explicit: "claude", cwd: "/w", isTrusted: { _ in true }) == nil)
        #expect(PlanCLI.find(ClaudePlan.tool, path: nil, home: "/h", explicit: "./claude", cwd: "/w", isTrusted: { _ in true }) == nil)
    }

    @Test func ownershipRule() {
        let me: UInt32 = 501
        #expect(PlanCLI.safeOwner(uid: me, gid: 20, mode: 0o755, me: me))
        #expect(PlanCLI.safeOwner(uid: 0, gid: 0, mode: 0o755, me: me))
        #expect(PlanCLI.safeOwner(uid: me, gid: 80, mode: 0o775, me: me))  // Homebrew: admin-writable
        #expect(!PlanCLI.safeOwner(uid: me, gid: 20, mode: 0o775, me: me))  // staff-writable
        #expect(!PlanCLI.safeOwner(uid: me, gid: 20, mode: 0o757, me: me))  // world-writable
        #expect(!PlanCLI.safeOwner(uid: 502, gid: 20, mode: 0o755, me: me))  // someone else's
    }

    @Test func trustedExecutableOnDisk() throws {
        let fm = FileManager.default
        let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("ffclaude-\(UUID().uuidString)")
        try fm.createDirectory(at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o755])
        defer { try? fm.removeItem(at: dir) }
        let exe = dir.appendingPathComponent("claude").path
        fm.createFile(atPath: exe, contents: Data("#!/bin/sh\n".utf8), attributes: [.posixPermissions: 0o755])
        #expect(PlanCLI.trustedExecutable(exe))
        #expect(!PlanCLI.trustedExecutable("claude"))  // relative
        try fm.setAttributes([.posixPermissions: 0o757], ofItemAtPath: exe)
        #expect(!PlanCLI.trustedExecutable(exe))
        try fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: exe)
        try fm.setAttributes([.posixPermissions: 0o777], ofItemAtPath: dir.path)
        #expect(!PlanCLI.trustedExecutable(exe))
        try fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: dir.path)
        #expect(!PlanCLI.trustedExecutable(dir.path))  // a folder is not an executable
    }

    @Test func loginStatusGetsATrimmedEnvironment() {
        let env = ["HOME": "/h", "USER": "u", "PATH": ".:/evil", "OPENAI_API_KEY": "sk-x", "FREEFALL_APP_KEYS": "OPENAI_API_KEY",
                   "LC_ALL": "C", "HTTPS_PROXY": "http://p"]
        let out = PlanCLI.childEnvironment(env, binary: "/h/.local/bin/claude", home: "/h", isSafeFolder: { $0 != "/h/.bun/bin" })
        #expect(out["OPENAI_API_KEY"] == nil && out["FREEFALL_APP_KEYS"] == nil)
        #expect(out["LC_ALL"] == "C" && out["HTTPS_PROXY"] == "http://p" && out["HOME"] == "/h")
        let path = (out["PATH"] ?? "").split(separator: ":").map(String.init)
        #expect(path.first == "/h/.local/bin" && path.allSatisfy { $0.hasPrefix("/") })
        #expect(!path.contains("/evil") && !path.contains("/h/.bun/bin"))
    }

    @Test func onlyAPlanSignInIsUsable() {
        #expect(PlanCLI.SignIn.plan.usable && !PlanCLI.SignIn.apiKey.usable && !PlanCLI.SignIn.missing.usable)
        for s in [PlanCLI.SignIn.unchecked, .missing, .plan, .apiKey, .signedOut, .unknown] {
            #expect(!s.summary(ClaudePlan.tool).isEmpty && !s.summary(ClaudePlan.tool).contains("sk-"))
        }
    }
}
