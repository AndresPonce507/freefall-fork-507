import Foundation

enum HistoryStore {
    static var url: URL {
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Freefall")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("history.json")
    }
    /// His requests are in this file: owner only, whatever mode an older version gave it.
    static func keepPrivate(_ file: URL) { try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path) }
    static func load() -> [TaskRecord] {
        keepPrivate(url)
        guard let d = try? Data(contentsOf: url) else { return [] }
        return (try? JSONDecoder().decode([TaskRecord].self, from: d)) ?? []
    }
    static func save(_ t: [TaskRecord]) {
        if let d = try? JSONEncoder().encode(Array(t.prefix(200))) { try? d.write(to: url, options: .atomic); keepPrivate(url) }
    }
    private static let queue = DispatchQueue(label: "freefall.history", qos: .utility)
    /// Once when a task ends, in order, off the main thread.
    static func saveInBackground(_ t: [TaskRecord]) { queue.async { save(t) } }
}
