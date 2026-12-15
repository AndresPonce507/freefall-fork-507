import CoreServices
import Foundation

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
        guard let query = query(for: name) else { return [] }
        let root = home.hasSuffix("/") ? String(home.dropLast()) : home
        let inside = search(query, root).filter { isInside($0.path, root: root) }
        return inside.sorted { $0.modified > $1.modified }.prefix(maxResults).map(\.path)
    }

    /// Every word must appear in the file name. Wildcards are dropped and quotes and backslashes escaped, so a name stays a literal.
    static func query(for name: String) -> String? {
        let words = name.split(whereSeparator: \.isWhitespace).map { word in
            word.filter { $0 != "*" && !$0.isNewline }.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"")
        }.filter { !$0.isEmpty }.prefix(maxWords)
        return words.isEmpty ? nil : words.map { "kMDItemFSName == \"*\($0)*\"cd" }.joined(separator: " && ")
    }

    private static let unsafe = CharacterSet.controlCharacters.union(.newlines)

    private static func isInside(_ path: String, root: String) -> Bool {
        guard path.hasPrefix(root + "/"), !path.hasPrefix(root + "/Library/"), !path.unicodeScalars.contains(where: unsafe.contains) else { return false }
        return !path.split(separator: "/").contains { $0.hasPrefix(".") }
    }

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
