import Foundation
import Testing
@testable import FreefallCore

private let answer = #"{"type": "control_response", "response": {"subtype": "success", "request_id": "use", "response": {"rate_limits_available": true, "rate_limits": {"five_hour": null, "seven_day": {"utilization": 97, "utilization_precise": 96.3, "resets_at": "2026-12-17T19:00:00.183684+00:00"}, "limits": []}}}}"#
private let now = Date(timeIntervalSince1970: 1_797_300_000)  // 2026-12-15, a Tuesday
private var utc: Calendar { var c = Calendar(identifier: .gregorian); c.timeZone = TimeZone(identifier: "UTC")!; return c }
private func window(_ p: Int, plusHours h: Double) -> PlanUse.Window { .init(percent: p, resets: now.addingTimeInterval(h * 3600)) }

@Test func theRealAnswerGives97PercentOfTheWeekAndItsResetTime() {
    var seen: [(args: [String], config: String?, input: String)] = []
    let use = PlanUse.fetch(env: ["PATH": "/usr/bin"], binary: "/usr/bin/claude", home: "/nonexistent-home", nvmBins: [], now: now) { args, env, input in
        seen.append((args, env["CLAUDE_CONFIG_DIR"], input))
        return (0, "{\"type\":\"system\"}\n" + answer + "\n")
    }
    #expect(seen.count == 1 && seen[0].config == nil)
    #expect(seen[0].input == PlanUse.request && seen[0].args.prefix(2) == ["-p", "--input-format"] && seen[0].args.contains("--safe-mode"))
    #expect(use?.title == "97%")
    #expect(use?.sentence(at: now, calendar: utc) == "Claude plan: 97% of this week used, resets Thursday at 7 PM.")
    let both = PlanUse(week: window(42, plusHours: 60), fiveHours: window(10, plusHours: 3), read: now)
    #expect(both.sentence(at: now, calendar: utc) == "Claude plan: 42% of this week used, resets Thursday at 2 PM. Last 5 hours: 10%.")
    let five = PlanUse(week: nil, fiveHours: window(100, plusHours: 3), read: now)
    #expect(five.title == "100%" && five.sentence(at: now, calendar: utc).hasPrefix("Claude plan: 100% of the last 5 hours used, resets today at "))
    #expect(PlanUse(week: window(250, plusHours: 3), fiveHours: nil, read: now).title == "100%")
    #expect(PlanUse(week: window(0, plusHours: 3), fiveHours: nil, read: now).title == "0%")
}

@Test func anErrorAnOldClaudeOrAnAnswerWithoutNumbersGivesNothing() {
    let error = #"{"type":"control_response","response":{"subtype":"error","request_id":"use","error":"Unsupported control request subtype: get_usage"}}"#
    let none = #"{"type":"control_response","response":{"subtype":"success","request_id":"use","response":{"rate_limits_available":false}}}"#
    let nulls = #"{"type":"control_response","response":{"subtype":"success","request_id":"use","response":{"rate_limits":{"five_hour":null,"seven_day":null}}}}"#
    for text in [error, none, nulls, "", "not json", #"{"type":"system"}"#] { #expect(PlanUse.parse(text, read: now) == nil) }
    #expect(PlanUse.fetch(env: [:], binary: "/x/claude", home: "/nonexistent-home", nvmBins: [], now: now) { _, _, _ in (1, answer) } == nil)
    #expect(PlanUse.fetch(env: [:], binary: "/x/claude", home: "/nonexistent-home", nvmBins: [], now: now) { _, _, _ in nil } == nil)
}

@Test func theNumberStandsRightAfterTheIconOnOrOffAndNotAtAllWhenNotChosen() {
    let use = PlanUse(week: window(42, plusHours: 60), fiveHours: nil, read: now)
    #expect(PlanUse.barTitle(use, rest: "Screen → Anthropic") == " 42% Screen → Anthropic")
    #expect(PlanUse.barTitle(use, rest: nil) == " 42%")
    #expect(PlanUse.barTitle(nil, rest: "Screen → Anthropic") == " Screen → Anthropic")
    #expect(PlanUse.barTitle(nil, rest: nil) == "")
}

@Test func itAsksEveryFiveMinutesAndAfterATaskAtMostOncePerMinuteNeverTwoAtOnce() {
    var asking = PlanUseAsking()
    let first = asking.begin(now: now, afterTask: false)
    let twoAtOnce = asking.begin(now: now.addingTimeInterval(400), afterTask: false)
    _ = asking.end()
    let tooSoon = asking.begin(now: now.addingTimeInterval(30), afterTask: true)
    let later = asking.begin(now: now.addingTimeInterval(70), afterTask: true)
    _ = asking.end()
    let timer = asking.begin(now: now.addingTimeInterval(80), afterTask: false)
    #expect(PlanUseAsking.every == 300 && PlanUseAsking.afterTask == 10)
    #expect(first && !twoAtOnce && !tooSoon && later && timer)
}

@Test func aNumberOlderThanAnHourOrPastItsResetTimeIsNotShown() {
    let use = PlanUse(week: window(42, plusHours: 60), fiveHours: window(10, plusHours: 3), read: now)
    #expect(use.current(at: now.addingTimeInterval(3599)) == use)
    #expect(use.current(at: now.addingTimeInterval(3601)) == nil)
    let slept = PlanUse(week: window(42, plusHours: -1), fiveHours: window(10, plusHours: 3), read: now)
    #expect(slept.current(at: now)?.title == "10%")
    #expect(PlanUse(week: window(42, plusHours: -1), fiveHours: nil, read: now).current(at: now) == nil)
}

@Test func theNumberIsAskedOnceOfOneAccountTheOneTheEngineUses() throws {
    let fm = FileManager.default
    func configs(_ home: String) -> [String?] {
        var seen: [String?] = []
        _ = PlanUse.fetch(env: ["PATH": "/usr/bin"], binary: "/usr/bin/claude", home: home, nvmBins: [], now: now) { _, env, _ in
            seen.append(env["CLAUDE_CONFIG_DIR"]); return nil  // no answer: still no second try
        }
        return seen
    }
    let home = NSTemporaryDirectory() + "pm-" + UUID().uuidString
    defer { try? fm.removeItem(atPath: home) }
    #expect(configs(home) == [nil])  // no own folder: the usual sign-in
    try fm.createDirectory(atPath: home + "/.freefall/claude", withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    #expect(configs(home) == [home + "/.freefall/claude"])  // own folder, even when it is signed out
    fm.createFile(atPath: home + "/.freefall/claude/settings.local.json", contents: Data(#"{"apiKeyHelper":"x"}"#.utf8))
    #expect(configs(home) == [nil])  // unsafe: the engine uses the usual sign-in, so does the number
}

@Test func theOwnFolderIsUsedOnlyByTheEnginesRuleAndAQuestionNeverChangesItsRights() throws {
    let fm = FileManager.default
    let home = NSTemporaryDirectory() + "pf-" + UUID().uuidString
    let dir = ClaudePlan.folder(home: home)
    defer { try? fm.removeItem(atPath: home) }
    try fm.createDirectory(atPath: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o755])
    #expect(throws: (any Error).self) { try ClaudePlan.prepareFolder(home: home, create: false) }
    #expect(((try fm.attributesOfItem(atPath: dir))[.posixPermissions] as? NSNumber)?.intValue == 0o755)
    try fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: dir)
    #expect(try ClaudePlan.prepareFolder(home: home, create: false) == dir)
    for name in ["settings.json", "settings.local.json"] {
        for body in [#"{"env":{}}"#, #"{"apiKeyHelper":"x"}"#] {
            fm.createFile(atPath: dir + "/" + name, contents: Data(body.utf8))
            #expect(throws: (any Error).self) { try ClaudePlan.prepareFolder(home: home, create: false) }
        }
        try fm.removeItem(atPath: dir + "/" + name)
    }
}

@Test func aNewSignInIsAskedAgainAsSoonAsTheRunningQuestionEnds() {
    var asking = PlanUseAsking()
    let first = asking.begin(now: now, afterTask: false)
    let queued = asking.begin(now: now, afterTask: false, signIn: true)
    let again = asking.end()
    let second = asking.begin(now: now, afterTask: false)
    let plain = asking.end()
    #expect(first && !queued && again && second && !plain)
}
