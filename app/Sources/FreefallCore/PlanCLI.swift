import Foundation

/// The subscription plan that runs through a command-line tool (Claude through
/// Claude Code): where to find the tool, the environment it runs in, and the
/// sign-in categories. Pure, so it is testable.
///
/// Freefall never installs or downloads a tool, and never opens its credential
/// files: it only runs the tool's own status command and keeps a category.
public enum PlanCLI {
    /// One command-line tool a plan runs through.
    public struct Tool: Equatable, Sendable {
        public let plan: String  // "Claude", in plain words
        public let name: String  // "Claude Code"
        public let command: String  // "claude", looked up in the usual folders
        public let envVar: String  // an absolute path here is the only one tried
        public let statusArguments: [String]  // the tool's own sign-in status command
        public let signInHint: String  // one sentence: how to sign in
    }

    public enum SignIn: Equatable, Sendable {
        case unchecked, missing, plan, apiKey, signedOut, unknown

        /// One plain sentence for Settings and onboarding.
        public func summary(_ tool: Tool) -> String {
            switch self {
            case .unchecked: return "Checking for the \(tool.name)"
            case .missing: return "\(tool.name) not found. Install it first. \(tool.signInHint)"
            case .plan: return "\(tool.name) found, signed in with your \(tool.plan) plan."
            case .apiKey: return "\(tool.name) is signed in with an API key, not your \(tool.plan) plan. \(tool.signInHint)"
            case .signedOut: return "\(tool.name) found but not signed in. \(tool.signInHint)"
            case .unknown: return "\(tool.name) found; could not tell if it is signed in."
            }
        }

        /// The option can be turned on only with a plan sign-in.
        public var usable: Bool { self == .plan }
    }

    /// The usual install folders, searched before PATH so an earlier PATH
    /// folder cannot shadow a normal install. Kept in step with
    /// `_candidate_dirs` in src/freefall/providers/trusted_bin.py.
    public static func candidateDirectories(home: String, nvmBins: [String] = []) -> [String] {
        ["\(home)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "\(home)/.npm-global/bin",
         "\(home)/.bun/bin", "\(home)/.volta/bin", "\(home)/.cargo/bin"] + nvmBins.sorted(by: >)
    }

    /// PATH folders that may be searched: absolute only. Empty, relative and
    /// current-folder entries are skipped, so PATH=. never runs ./claude.
    public static func pathDirectories(_ path: String?, cwd: String?) -> [String] {
        let here = cwd.map { ($0 as NSString).standardizingPath }
        return (path ?? "").split(separator: ":", omittingEmptySubsequences: true).map(String.init).filter {
            $0.hasPrefix("/") && ($0 as NSString).standardizingPath != here
        }
    }

    /// The absolute path of the first trusted tool. An explicit choice
    /// (`explicit`, the tool's environment variable) must be absolute and
    /// trusted, and nothing else is tried. `isTrusted` checks an absolute path.
    public static func find(_ tool: Tool, path: String?, home: String, explicit: String? = nil, nvmBins: [String] = [],
                            cwd: String? = FileManager.default.currentDirectoryPath,
                            isTrusted: (String) -> Bool) -> String? {
        if let explicit, !explicit.trimmingCharacters(in: .whitespaces).isEmpty {
            let p = (explicit as NSString).expandingTildeInPath
            return p.hasPrefix("/") && isTrusted(p) ? p : nil
        }
        var seen = Set<String>()
        for dir in candidateDirectories(home: home, nvmBins: nvmBins) + pathDirectories(path, cwd: cwd)
        where dir.hasPrefix("/") && seen.insert(dir).inserted {
            let candidate = (dir as NSString).appendingPathComponent(tool.command)
            if isTrusted(candidate) { return candidate }
        }
        return nil
    }

    /// Owned by root or this user, not writable by others, and group-writable
    /// only for wheel or admin (Homebrew's /opt/homebrew/bin is admin-writable).
    public static func safeOwner(uid: UInt32, gid: UInt32, mode: UInt16, me: UInt32) -> Bool {
        guard uid == 0 || uid == me, mode & 0o002 == 0 else { return false }
        return mode & 0o020 == 0 || gid == 0 || gid == 80
    }

    /// An absolute executable file that only root, admins or this user can
    /// replace: the file, its folder, and the file and folder a symlink points
    /// to. Same rule as `trusted_executable` in the brain.
    public static func trustedExecutable(_ path: String, fm: FileManager = .default, me: UInt32 = getuid()) -> Bool {
        guard path.hasPrefix("/") else { return false }
        let real = (path as NSString).resolvingSymlinksInPath
        var isDir: ObjCBool = false
        guard fm.fileExists(atPath: real, isDirectory: &isDir), !isDir.boolValue, fm.isExecutableFile(atPath: real)
        else { return false }
        let checks = Set([(path as NSString).deletingLastPathComponent, real, (real as NSString).deletingLastPathComponent])
        return checks.allSatisfy { safeItem($0, fm: fm, me: me) }
    }

    /// `safeOwner` for an item on disk; false when it cannot be read.
    public static func safeItem(_ p: String, fm: FileManager = .default, me: UInt32 = getuid()) -> Bool {
        guard let a = try? fm.attributesOfItem(atPath: p),
              let uid = (a[.ownerAccountID] as? NSNumber)?.uint32Value,
              let gid = (a[.groupOwnerAccountID] as? NSNumber)?.uint32Value,
              let mode = (a[.posixPermissions] as? NSNumber)?.uint16Value else { return false }
        return safeOwner(uid: uid, gid: gid, mode: mode, me: me)
    }

    /// The environment a status command gets: no keys, PATH of trusted folders only.
    public static func childEnvironment(_ env: [String: String], binary: String, home: String, nvmBins: [String] = [],
                                        isSafeFolder: (String) -> Bool = { safeItem($0) }) -> [String: String] {
        let keep: Set<String> = ["HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "TERM",
                                 "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "ALL_PROXY",
                                 "https_proxy", "http_proxy", "no_proxy", "all_proxy", "__CF_USER_TEXT_ENCODING"]
        var out = env.filter { keep.contains($0.key) || $0.key.hasPrefix("LC_") }
        var path: [String] = []
        let dirs = [(binary as NSString).deletingLastPathComponent,
                    ((binary as NSString).resolvingSymlinksInPath as NSString).deletingLastPathComponent]
            + candidateDirectories(home: home, nvmBins: nvmBins) + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
        for d in dirs where d.hasPrefix("/") && !path.contains(d) && isSafeFolder(d) { path.append(d) }
        out["PATH"] = path.joined(separator: ":")
        return out
    }
}
