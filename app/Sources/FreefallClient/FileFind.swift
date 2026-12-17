import CoreServices
import Foundation
import FreefallCore

public struct FileHit: Equatable, Sendable {
    public var path: String
    public var modified: Date
}

/// `find file "name"`: a Spotlight lookup that answers with paths only. It never opens or reads a file, and never leaves the home folder, ~/Library or a hidden folder.
public enum FileFind {
    public static let maxResults = 5
    private static let maxWords = 6
    private static let spotlightLimit = 500

    public static func find(_ name: String, home: String = NSHomeDirectory(), search: (_ query: String, _ scope: String) -> [FileHit] = spotlight) -> [String] {
        guard let ask = parse(name) else { return [] }
        let root = home.hasSuffix("/") ? String(home.dropLast()) : home
        let inside = search(ask.query, ask.downloads ? root + "/Downloads" : root).filter { OpenTarget.insideHome($0.path, root: root) }
        // "newest ..." is for opening: only what a spoken open may start.
        let hits = ask.newest ? inside.filter { OpenTarget.isDocument($0.path, home: root) } : inside
        return hits.sorted { $0.modified > $1.modified }.prefix(maxResults).map(\.path)
    }

    private static let latest: Set<String> = ["newest", "latest", "recent"]
    private static let downloadWords: Set<String> = ["download", "downloads", "downloaded"]
    private static let kinds = [
        "pdf": "kMDItemContentTypeTree == \"com.adobe.pdf\"", "spreadsheet": "kMDItemContentTypeTree == \"public.spreadsheet\"",
        "photo": "kMDItemContentTypeTree == \"public.image\"", "slides": "kMDItemContentTypeTree == \"public.presentation\"",
        "video": "kMDItemContentTypeTree == \"public.movie\"", "screenshot": "kMDItemIsScreenCapture == 1",
        "document": "(" + ["com.adobe.pdf", "org.openxmlformats.wordprocessingml.document", "com.microsoft.word.doc", "com.apple.iwork.pages.sffpages",
                           "public.rtf", "public.spreadsheet", "public.presentation"].map { "kMDItemContentTypeTree == \"\($0)\"" }.joined(separator: " || ") + ")",
    ]

    /// A kind word (pdf, photo...) matches by type, "download(s)" looks only in ~/Downloads, "newest" asks for the last 30 days;
    /// every other word must appear in the file name. Wildcards are dropped and quotes and backslashes escaped, so a name stays a literal.
    static func parse(_ name: String) -> (query: String, downloads: Bool, newest: Bool)? {
        var clauses: [String] = [], downloads = false, newest = false
        for word in name.split(whereSeparator: \.isWhitespace).prefix(maxWords) {
            let clean = word.filter { $0 != "*" && !$0.isNewline }.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"")
            let low = clean.lowercased()
            if clean.isEmpty { continue }
            if latest.contains(low) { newest = true } else if downloadWords.contains(low) { downloads = true }
            else { clauses.append(kinds[low] ?? "kMDItemFSName == \"*\(clean)*\"cd") }
        }
        guard downloads || !clauses.isEmpty else { return nil }
        if clauses.isEmpty { clauses = ["kMDItemContentTypeTree == \"public.content\""] }
        if newest { clauses.append("kMDItemFSContentChangeDate >= $time.today(-30)") }
        return (clauses.joined(separator: " && "), downloads, newest)
    }

    static func query(for name: String) -> String? { parse(name)?.query }

    public static func spotlight(query: String, scope: String) -> [FileHit] {
        guard let mdQuery = MDQueryCreate(kCFAllocatorDefault, query as CFString, nil, nil) else { return [] }
        MDQuerySetSearchScope(mdQuery, [scope] as CFArray, 0)
        MDQuerySetMaxCount(mdQuery, spotlightLimit)
        guard MDQueryExecute(mdQuery, CFOptionFlags(kMDQuerySynchronous.rawValue)) else { return [] }
        return (0..<MDQueryGetResultCount(mdQuery)).compactMap { index in
            guard let raw = MDQueryGetResultAtIndex(mdQuery, index) else { return nil }
            let item = Unmanaged<MDItem>.fromOpaque(raw).takeUnretainedValue()
            guard let path = MDItemCopyAttribute(item, kMDItemPath) as? String else { return nil }
            return FileHit(path: path, modified: MDItemCopyAttribute(item, kMDItemFSContentChangeDate) as? Date ?? .distantPast)
        }
    }
}
