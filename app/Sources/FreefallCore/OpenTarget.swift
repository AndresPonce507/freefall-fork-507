import Foundation

/// What `open "name"` means on this Mac: a plain folder, an app, or a web address.
///
/// Pure: the file system is injected, so tests need no real apps. Paths
/// resolve only to existing plain folders (never a file, a package or a
/// program); names resolve to a well-known home folder ("downloads",
/// "desktop") or to `<name>.app` in the usual application folders,
/// case-insensitively. A web address or mail link (`webSchemes` only) goes to
/// the default handler; any other scheme is refused. The client opens folders
/// in Finder and apps and links with NSWorkspace; nothing here launches anything.
public enum OpenTarget: Equatable, Sendable {
    case folder(path: String)
    case app(path: String)
    case web(url: String)

    public static let webSchemes: Set<String> = ["http", "https", "mailto"]
    /// The only fields a mail link keeps: `attach` would hand the mail app a file from this Mac.
    static let mailFields: Set<String> = ["to", "cc", "bcc", "subject", "body"]

    /// Spoken folder names -> path under the home folder ("" = home itself),
    /// or an absolute path.
    public static let folders: [String: String] = [
        "home": "", "home folder": "", "desktop": "Desktop", "documents": "Documents", "downloads": "Downloads",
        "pictures": "Pictures", "music": "Music", "movies": "Movies", "public": "Public",
        "applications": "/Applications",
    ]

    public static func appDirectories(home: String) -> [String] {
        ["/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
         "/System/Library/CoreServices", home + "/Applications"]
    }

    static func mailLink(_ url: URL) -> String? {
        // A "?" hidden in the address (%3F) would let `attach=` ride in a field the mail app reads as an address.
        guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false), !parts.path.contains("?") else { return nil }
        let kept = (parts.percentEncodedQueryItems ?? []).filter { mailFields.contains($0.name.lowercased()) }
        parts.percentEncodedQueryItems = kept.isEmpty ? nil : kept
        parts.fragment = nil
        return parts.url?.absoluteString
    }

    /// Other everyday names -> the app's name. A target only counts if it is installed (or running).
    static let aliases: [String: String] = {
        var a = ["vs code": "Visual Studio Code", "vscode": "Visual Studio Code", "code": "Visual Studio Code",
                 "settings": "System Settings", "system preferences": "System Settings", "imessage": "Messages",
                 "texts": "Messages", "itunes": "Music", "mensajes": "Messages", "correo": "Mail", "notas": "Notes",
                 "calendario": "Calendar", "contactos": "Contacts", "mapas": "Maps"]
        for m in ["word", "excel", "powerpoint", "outlook", "teams", "onenote"] { a[m] = "Microsoft " + m }
        return a
    }()
    /// What the safety check asks before opening (src/freefall/safety/offline.py SENSITIVE_APPS), squeezed to letters and digits.
    static let askFirst = ["terminal", "iterm", "ghostty", "warp", "scripteditor", "alacritty", "kitty", "wezterm", "hyper", "tabby",
                           "uninstall", "installer", "systemsettings", "systempreferences", "settings", "keychainaccess", "1password",
                           "bitwarden", "lastpass", "dashlane", "keepass", "enpass", "nordpass", "protonpass", "passwords"]

    /// Lower-case words without accents, hyphens and invisible characters.
    static func words(_ s: String) -> [String] {
        String(String.UnicodeScalarView(s.unicodeScalars.filter { $0.properties.generalCategory != .format }))
            .folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
            .split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }

    /// The one of `names` (apps, without ".app") that a spoken name means, else nil: the exact name, then an everyday
    /// other name, then the one app holding every spoken word as a whole word (fewest extra words; a tie finds none;
    /// one or two letters match exactly only). A guessed app the safety check asks about must be one the spoken name
    /// already carries, so "pass" or "keychain" never reach Passwords or Keychain Access.
    public static func pick(_ spoken: String, among names: [String]) -> String? {
        let low = spoken.lowercased().trimmingCharacters(in: .whitespaces)
        let exact = low.hasSuffix(".app") ? String(low.dropLast(4)) : low
        if let hit = names.first(where: { $0.lowercased() == exact }) { return hit }
        var w = words(exact).filter { $0 != "the" && $0 != "app" && $0 != "desktop" }
        if w.isEmpty { w = words(exact) }
        let key = w.joined(separator: " ")
        let said = w.joined()
        func safe(_ n: String) -> Bool {
            let c = words(n).joined()
            return !askFirst.contains { c.contains($0) } || askFirst.contains { said.contains($0) }
        }
        if let target = aliases[key], let hit = names.first(where: { $0.lowercased() == target.lowercased() }), safe(hit) { return hit }
        guard said.count > 2 else { return nil }
        var seen = Set<String>()
        let fits = names.filter { seen.insert($0.lowercased()).inserted && Set(w).isSubset(of: words($0)) }
        let fewest = fits.map { words($0).count }.min()
        let best = fits.filter { words($0).count == fewest }
        return best.count == 1 && safe(best[0]) ? best[0] : nil
    }

    /// Every app in the app folders: the folder's own apps, then those one folder deep ("/Applications/Adobe").
    static func installedApps(home: String, list: (String) -> [String]) -> [String] {
        var out: [String] = []
        for dir in appDirectories(home: home) {
            let top = list(dir)
            out += top.map { dir + "/" + $0 }
            if dir == "/Applications" || dir == home + "/Applications" {
                for sub in top where !sub.lowercased().hasSuffix(".app") { out += list(dir + "/" + sub).map { dir + "/" + sub + "/" + $0 } }
            }
        }
        return out.filter { $0.lowercased().hasSuffix(".app") }
    }

    /// - Parameters:
    ///   - isFolder: true when `path` is an existing plain folder (not a package).
    ///   - list: the entry names of a directory.
    public static func resolve(_ name: String, home: String, isFolder: (String) -> Bool,
                               list: (String) -> [String]) -> OpenTarget? {
        let n = name.trimmingCharacters(in: .whitespaces)
        guard !n.isEmpty, !n.contains("\0") else { return nil }
        if let url = URL(string: n), let scheme = url.scheme?.lowercased() {
            let hasTarget = scheme == "mailto" ? !url.path.isEmpty : url.host != nil
            guard webSchemes.contains(scheme), hasTarget else { return nil }
            if scheme == "mailto" { return mailLink(url).map { .web(url: $0) } }
            return .web(url: url.absoluteString)
        }
        if n.hasPrefix("/") || n == "~" || n.hasPrefix("~/") {
            let raw = n.hasPrefix("~") ? home + n.dropFirst() : n
            let path = (raw as NSString).standardizingPath
            return isFolder(path) ? .folder(path: path) : nil
        }
        let low = n.lowercased()
        if let sub = folders[low] {
            let path = sub.hasPrefix("/") ? sub : sub.isEmpty ? home : home + "/" + sub
            if isFolder(path) { return .folder(path: path) }
        }
        guard !n.contains("/") else { return nil }
        let paths = installedApps(home: home, list: list)
        func appName(_ p: String) -> String { String(p.split(separator: "/").last!.dropLast(4)) }
        guard let hit = pick(n, among: paths.map(appName)) else { return nil }
        return paths.first { appName($0) == hit }.map { .app(path: $0) }
    }
}
