import Foundation

/// How much of the Claude plan is used, read from `claude`'s own answer to a usage question (no model request).
/// Only the two percentages and their reset times are kept; nothing else of the answer is stored.
public struct PlanUse: Equatable, Sendable {
    public struct Window: Equatable, Sendable {
        public let percent: Int
        public let resets: Date
        public init(percent: Int, resets: Date) { self.percent = min(max(percent, 0), 100); self.resets = resets }
    }

    public var week: Window?
    public var fiveHours: Window?
    public var read: Date

    public init(week: Window?, fiveHours: Window?, read: Date) { self.week = week; self.fiveHours = fiveHours; self.read = read }

    public static let request = #"{"type":"control_request","request_id":"use","request":{"subtype":"get_usage","skip_behaviors":true}}"#
    public static let arguments = ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--safe-mode",
                                   "--disable-slash-commands", "--strict-mcp-config", "--tools", "", "--no-session-persistence",
                                   "--permission-mode", "dontAsk"]
    static let keepFor: TimeInterval = 3600

    /// The `control_response` line of the program's output -> the two windows; nil for an error, an old Claude or no numbers.
    public static func parse(_ output: String, read: Date) -> PlanUse? {
        for line in output.split(whereSeparator: \.isNewline) {
            guard let json = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any],
                  json["type"] as? String == "control_response",
                  let outer = json["response"] as? [String: Any], outer["subtype"] as? String == "success",
                  let limits = (outer["response"] as? [String: Any])?["rate_limits"] as? [String: Any] else { continue }
            let use = PlanUse(week: window(limits["seven_day"]), fiveHours: window(limits["five_hour"]), read: read)
            return use.week == nil && use.fiveHours == nil ? nil : use
        }
        return nil
    }

    private static func window(_ any: Any?) -> Window? {
        guard let w = any as? [String: Any], let used = w["utilization"] as? Double, let at = w["resets_at"] as? String,
              let resets = ISO8601DateFormatter().date(from: at.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression))
        else { return nil }
        return Window(percent: Int(min(max(used, 0), 100).rounded()), resets: resets)
    }

    public typealias Runner = (_ arguments: [String], _ env: [String: String], _ input: String) -> (exit: Int32, output: String)?

    /// Asks `claude` once, as the engine would: Freefall's own sign-in folder when it is there and safe (no answer: no number),
    /// else his usual sign-in.
    public static func fetch(env: [String: String], binary: String, home: String, nvmBins: [String], now: Date,
                             fm: FileManager = .default, run: Runner) -> PlanUse? {
        var e = PlanCLI.childEnvironment(env, binary: binary, home: home, nvmBins: nvmBins)
        e["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
        if let dir = try? ClaudePlan.prepareFolder(home: home, create: false, fm: fm) { e["CLAUDE_CONFIG_DIR"] = dir }
        guard let r = run(arguments, e, request), r.exit == 0 else { return nil }
        return parse(r.output, read: now)
    }

    /// What is still true now: nothing after an hour, and a window past its reset time is dropped.
    public func current(at now: Date) -> PlanUse? {
        guard now.timeIntervalSince(read) <= Self.keepFor else { return nil }
        let live = PlanUse(week: week.flatMap { $0.resets > now ? $0 : nil }, fiveHours: fiveHours.flatMap { $0.resets > now ? $0 : nil }, read: read)
        return live.week == nil && live.fiveHours == nil ? nil : live
    }

    /// "42%": this week's use, or the 5-hour one when there is no weekly number.
    public var title: String { "\((week ?? fiveHours).map(\.percent) ?? 0)%" }

    public func sentence(at now: Date, calendar: Calendar = .current) -> String {
        guard let main = week ?? fiveHours else { return "" }
        let what = week == nil ? "of the last 5 hours" : "of this week"
        let more = week != nil ? fiveHours.map { " Last 5 hours: \($0.percent)%." } ?? "" : ""
        return "Claude plan: \(main.percent)% \(what) used, resets \(Self.when(main.resets, now: now, calendar: calendar)).\(more)"
    }

    private static func when(_ date: Date, now: Date, calendar: Calendar) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = calendar.timeZone
        f.dateFormat = calendar.component(.minute, from: date) == 0 ? "h a" : "h:mm a"
        let time = f.string(from: date)
        f.dateFormat = "EEEE"
        return "\(calendar.isDate(date, inSameDayAs: now) ? "today" : f.string(from: date)) at \(time)"
    }

    /// Menu-bar text: the number right after the icon, then the text that was there (nil while Freefall is off).
    public static func barTitle(_ use: PlanUse?, rest: String?) -> String {
        let parts = [use?.title, rest].compactMap { $0 }
        return parts.isEmpty ? "" : " " + parts.joined(separator: " ")
    }
}

/// When to ask: one question at a time; after a task at most once a minute; a new sign-in is asked again once the running one ends.
public struct PlanUseAsking: Sendable {
    public static let every: TimeInterval = 300
    public static let afterTask: TimeInterval = 10
    static let gap: TimeInterval = 60
    private var running = false
    private var last: Date?
    private var again = false

    public init() {}

    public mutating func begin(now: Date, afterTask: Bool, signIn: Bool = false) -> Bool {
        if running { again = again || signIn; return false }
        if afterTask, let last, now.timeIntervalSince(last) < Self.gap { return false }
        running = true
        last = now
        return true
    }

    /// True when a new sign-in came in meanwhile: the answer just read may be the old account's.
    public mutating func end() -> Bool { running = false; defer { again = false }; return again }
}
