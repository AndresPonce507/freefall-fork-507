// F1. Goes in app/Tests/FreefallAppTests/. Fails today: TalkKey.working does not exist, and
// main.swift:115 passes `state.current != nil`, which is true for any record still "active"
// in history.json (app quit or crashed mid-task, brain restarted, connection lost).
import Foundation
import Testing
@testable import FreefallApp

@Test func aTaskLeftActiveByAnOlderSessionDoesNotBlockTalking() {
    let ghost = TaskRecord(id: "1", run: "old/t1", title: "Reply", state: "active", started: Date(), mode: "background")
    #expect(!TalkKey.working(tasks: [ghost], session: "new", connected: true))
    #expect(!TalkKey.working(tasks: [ghost], session: "old", connected: false))
    let running = TaskRecord(id: "2", run: "new/t1", title: "Reply", state: "active", started: Date(), mode: "background")
    #expect(TalkKey.working(tasks: [running, ghost], session: "new", connected: true))
    #expect(!TalkKey.working(tasks: [running], session: "new", connected: true, stopped: true))
}
