import Testing
@testable import FreefallCore

/// Everyday spoken app names ("Open Chrome") find the app; a guess between two never opens one.
@Suite struct OpenNamesTests {
    let home = "/Homes/me"
    var apps: [String: [String]] = [
        "/Applications": ["Google Chrome.app", "Google Drive.app", "Visual Studio Code.app", "Microsoft Word.app",
                          "WhatsApp.app", "OneNote.app", "Adobe", "Notes.txt"],
        "/Applications/Adobe": ["Adobe Photoshop 2026.app"],
        "/Homes/me/Applications": ["Herdr.app"],
        "/System/Applications": ["System Settings.app", "Notes.app", "Passwords.app", "Messages.app", "Mail.app"],
        "/System/Library/CoreServices": ["Finder.app"],
        "/System/Applications/Utilities": ["Terminal.app", "Keychain Access.app", "Script Editor.app"],
    ]

    func resolve(_ name: String, _ extra: [String: [String]] = [:]) -> String? {
        let all = apps.merging(extra) { $1 }
        guard case .app(let p) = OpenTarget.resolve(name, home: home, isFolder: { _ in false }, list: { all[$0] ?? [] }) else { return nil }
        return String(p.split(separator: "/").last!.dropLast(4))
    }

    @Test func everydayNamesFindTheApp() {
        #expect(resolve("chrome") == "Google Chrome")
        #expect(resolve("VS Code") == "Visual Studio Code")
        #expect(resolve("settings") == "System Settings")
        #expect(resolve("word") == "Microsoft Word")
        #expect(resolve("whatsapp") == "WhatsApp")
        #expect(resolve("The Chrome app") == "Google Chrome")
        #expect(resolve("google-chrome") == "Google Chrome")
        #expect(resolve("Chrome\u{200B}") == "Google Chrome")
        #expect(resolve("correo") == "Mail" && resolve("finder") == "Finder")  // the Spanish name; Finder lives in CoreServices
        #expect(resolve("chrome desktop app") == "Google Chrome")
    }

    @Test func musicIsTheAppUnlessItIsNotInstalled() {
        func target(_ n: String, _ list: [String: [String]]) -> OpenTarget? {
            OpenTarget.resolve(n, home: home, isFolder: { $0 == "/Homes/me/Music" }, list: { list[$0] ?? [] })
        }
        let withMusic = ["/System/Applications": ["Music.app"]]
        #expect(target("music", withMusic) == .app(path: "/System/Applications/Music.app"))
        #expect(target("apple music", withMusic) == .app(path: "/System/Applications/Music.app"))
        #expect(target("music", [:]) == .folder(path: "/Homes/me/Music"))  // no Music.app: the folder, as before
        #expect(target("~/Music", withMusic) == .folder(path: "/Homes/me/Music"))  // "music folder" says the path
    }

    @Test func aPlainFolderNameListsNoAppFolder() {
        var listed: [String] = []
        let target = OpenTarget.resolve("downloads", home: home, isFolder: { $0 == "/Homes/me/Downloads" }, list: { listed.append($0); return [] })
        #expect(target == .folder(path: "/Homes/me/Downloads") && listed.isEmpty)
        let apps = OpenTarget.resolve("downloads", home: home, isFolder: { _ in false }, list: { $0 == "/Applications" ? ["Downloads.app"] : [] })
        #expect(apps == .app(path: "/Applications/Downloads.app"))  // no such folder: the apps are tried
    }

    @Test func tiesFindNoneAndExactWins() {
        #expect(resolve("google") == nil)  // Chrome and Drive fit equally
        #expect(resolve("notes") == "Notes")  // exact beats OneNote-style matches
        #expect(resolve("code", ["/Applications": ["Code.app", "Visual Studio Code.app"]]) == "Code")
        #expect(resolve("chrome canary", ["/Applications": ["Google Chrome.app", "Google Chrome Canary.app"]]) == "Google Chrome Canary")
        #expect(resolve("chrome", ["/Applications": ["Google Chrome.app", "Google Chrome Canary.app"]]) == "Google Chrome")
        #expect(resolve("go") == nil && resolve("ch") == nil)  // one or two letters match exactly only
    }

    @Test func foldersOneDeepAndHomeAreSearched() {
        #expect(resolve("photoshop") == "Adobe Photoshop 2026")
        #expect(resolve("herdr") == "Herdr")
    }

    @Test func runningAppsUseTheSameRule() {
        let running = ["Finder", "Google Chrome", "Visual Studio Code"]
        #expect(OpenTarget.pick("chrome", among: running) == "Google Chrome")
        #expect(OpenTarget.pick("vscode", among: running) == "Visual Studio Code")
        #expect(OpenTarget.pick("safari", among: running) == nil)
    }

    @Test func neverGuessesTerminalScriptOrPasswordApps() {
        #expect(resolve("pass") == nil && resolve("keychain") == nil && resolve("script") == nil)
        #expect(resolve("preferences") == nil)  // the safety check does not ask for this name
        #expect(resolve("terminal") == "Terminal" && resolve("passwords") == "Passwords" && resolve("system settings") == "System Settings")
    }
}
