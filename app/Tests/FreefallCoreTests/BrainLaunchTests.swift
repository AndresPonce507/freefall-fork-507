import Testing
@testable import FreefallCore

@Suite struct BrainLaunchTests {
    static let fake = "sk-or-v1-" + String(repeating: "x", count: 16)  // synthetic, built at runtime
    @Test func providerSpecUsesModelOrDefault() {
        #expect(BrainLaunch.providers.map(\.name) == ["Claude plan", "Demo"])
        #expect(BrainLaunch.spec(provider: "Claude plan", model: "  ") == "claude-plan:claude-sonnet-5-5")
        #expect(BrainLaunch.spec(provider: "Demo", model: "") == "fake:demo")
    }

    @Test func migrated_old_choice_becomes_claude_plan() {
        let consent = Disclosure.Consent(accepted: ["Anthropic"])
        for old in ["ChatGPT plan", "OpenAI", "Gemini", "Local", "nonsense", "Claude plan"] {
            #expect(BrainLaunch.migrated(stored: old, consent: consent) == .use("Claude plan"), "\(old)")
        }
    }

    @Test func migration_waits_when_consent_lacks_anthropic() {
        for consent in [Disclosure.Consent(accepted: ["OpenAI"]), Disclosure.Consent(accepted: []), Disclosure.Consent()] {
            for (old, want) in [("ChatGPT plan", BrainLaunch.Migrated.askFirst), ("Gemini", .askFirst), ("Demo", .use("Demo"))] {
                #expect(BrainLaunch.migrated(stored: old, consent: consent) == want, "\(old)")
            }
        }
    }

    @Test func childEnvironmentAddsOnlyTheExitAndOutputSwitches() {
        let env = BrainLaunch.childEnvironment(base: ["PATH": "/usr/bin"])
        #expect(env == ["PATH": "/usr/bin", "FREEFALL_EXIT_WITH_APP": "1", "PYTHONUNBUFFERED": "1"])
    }

    @Test func redactScrubsKeysAndTokenShapes() {
        let key = "plain-synthetic-value-42"
        let t = BrainLaunch.redact("bad \(key) Bearer abcdef123456 sk-or-v1-abcdef123 ?key=AIzaXYZ&alt=sse", secrets: [key, "short"])
        #expect(!t.contains(key) && !t.contains("abcdef123456") && !t.contains("sk-or") && !t.contains("AIzaXYZ"))
        #expect(t.contains("Bearer [redacted]") && t.contains("alt=sse") && t.hasPrefix("bad "))
    }

    @Test func demoModelAlwaysGetsADryRun() {
        // Demo picked with Drive allowed: the scripted click and typing must stay a dry run
        // (or Guide, which never acts and refuses those lines in the executor).
        for requested in InputMode.allCases {
            for consent in [false, true] {
                #expect(BrainLaunch.effectiveMode(requested: requested, provider: "Demo", driveConsent: consent)
                        == (requested == .guide ? .guide : .dryRun))
            }
        }
        #expect(BrainLaunch.provider(named: "Demo").scripted)
        #expect(BrainLaunch.providers.filter(\.scripted).map(\.name) == ["Demo"])
        // Real models keep the requested mode; Drive still needs consent.
        #expect(BrainLaunch.effectiveMode(requested: .drive, provider: "Claude plan", driveConsent: true) == .drive)
        #expect(BrainLaunch.effectiveMode(requested: .drive, provider: "Claude plan", driveConsent: false) == .background)
        #expect(BrainLaunch.effectiveMode(requested: .background, provider: "Claude plan", driveConsent: false) == .background)
        #expect(BrainLaunch.effectiveMode(requested: .dryRun, provider: "Claude plan", driveConsent: true) == .dryRun)
    }

    @Test func onlyLocalURLsAreStarted() {
        let a = BrainLaunch.localEndpoint("ws://127.0.0.1:8765/v1/session")
        #expect(a?.host == "127.0.0.1" && a?.port == 8765)
        let b = BrainLaunch.localEndpoint("ws://localhost:9000/v1/session")
        #expect(b?.host == "127.0.0.1" && b?.port == 9000)
        #expect(BrainLaunch.localEndpoint("ws://localhost/v1/session")!.port == 8765)
        #expect(BrainLaunch.localEndpoint("wss://brain.example.com/v1/session") == nil)
        #expect(BrainLaunch.localEndpoint("not a url") == nil)
    }

    let app = "/src/freefall/app/build/Freefall.app"

    func command(_ install: BrainLaunch.Install?, files: Set<String>) throws -> BrainLaunch.Command {
        try BrainLaunch.command(install: install, bundlePath: app, uvCandidates: ["/u/.local/bin/uv", "/opt/homebrew/bin/uv"],
                                host: "127.0.0.1", port: 8765, providerSpec: "fake:demo", exists: { files.contains($0) })
    }

    @Test func prefersRecordedVenvThenVenvNextToTheApp() throws {
        #expect(BrainLaunch.rootNextTo(bundlePath: app) == "/src/freefall")
        let recorded = try command(.init(python: "/x/.venv/bin/python", root: "/x"), files: ["/x/.venv/bin/python", "/x/pyproject.toml"])
        #expect(recorded.executable == "/x/.venv/bin/python")
        #expect(recorded.arguments == ["-m", "freefall.cli", "serve", "--host", "127.0.0.1", "--port", "8765", "--provider", "fake:demo"])
        let near = try command(nil, files: ["/src/freefall/pyproject.toml", "/src/freefall/.venv/bin/python"])
        #expect(near.executable == "/src/freefall/.venv/bin/python")
    }

    @Test func fallsBackToUvThenExplains() throws {
        let uv = try command(nil, files: ["/src/freefall/pyproject.toml", "/opt/homebrew/bin/uv"])
        #expect(uv.executable == "/opt/homebrew/bin/uv")
        #expect(Array(uv.arguments.prefix(5)) == ["run", "--quiet", "--project", "/src/freefall", "python"])
        #expect(throws: BrainLaunch.LaunchError.notInstalled) { try command(nil, files: ["/opt/homebrew/bin/uv"]) }
        #expect(throws: BrainLaunch.LaunchError.notInstalled) { try command(.init(python: "/gone/python"), files: []) }
    }

    @Test func explainsCommonFailuresInPlainWords() {
        #expect(BrainLaunch.explain(logTail: "ModuleNotFoundError: No module named 'websockets'", port: 8765).contains("make app"))
        #expect(BrainLaunch.explain(logTail: "error: port 8765 is already in use.", port: 8765).hasPrefix("Port 8765 is taken"))
        #expect(BrainLaunch.explain(logTail: "PermissionError: ~/.freefall must be private (0700)", port: 1).contains("chmod 700"))
        #expect(BrainLaunch.explain(logTail: "boom\nValueError: bad provider\n\n", port: 1) == "The brain stopped: ValueError: bad provider")
        #expect(BrainLaunch.explain(logTail: "", port: 1).contains("brain.log"))
    }
}

@Test func aFullDiskIsNamedWhenTheBrainCannotStart() {
    let tail = "Traceback (most recent call last):\nOSError: [Errno 28] No space left on device\nCurrent thread 0x1 (most recent call first):\n  <no Python frame>"
    let said = BrainLaunch.explain(logTail: tail, port: 50000)
    #expect(said.localizedCaseInsensitiveContains("disk"), "he reads: \(said)")
}
