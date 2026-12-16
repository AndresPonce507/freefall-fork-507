import Foundation
import FreefallCore
import Testing
@testable import FreefallApp

/// "Replay in Dry-run" runs that one task as a dry run; the mode he picked is never touched and comes back by itself.
@MainActor @Test func replayInDryRunLeavesTheModeHePickedAlone() {
    let app = AppState()
    app.consent = Disclosure.Consent()  // not accepted: connect() stops before it could start anything
    app.mode = .background
    app.replayDryRun("open notes")
    #expect(app.mode == .background, "the replay changed his mode for good")
    #expect(app.effectiveMode == .dryRun)
    #expect(app.pendingText == ["open notes"])
    app.demoProgress(TaskUpdated(taskID: "1", state: "done", title: "open notes"))
    #expect(app.forcedMode == nil && app.effectiveMode == .background, "still in dry run after the replay ended")
}

/// The last page teaches the key that works and a command that answers at once.
@MainActor @Test func theFirstSuccessPageNamesTheRealKeyAndAnInstantCommand() {
    let body = OnboardingView(state: AppState(), page: .sayHi).copy.body
    #expect(body.contains(Freefall.talkShortcut) && body.contains(AppState.instantDemoText))
    #expect(!body.lowercased().contains("control"))
}

/// A task that finished after he reached the page is his first success; an older one (the dry run) is not.
@Test func onlyATaskThatLandedAfterTheLastPageCountsAsTheFirstSuccess() {
    let at = Date(timeIntervalSince1970: 100)
    let old = TaskRecord(id: "1", title: "dry run", state: "done", started: at.addingTimeInterval(-50), mode: "dryRun")
    let failed = TaskRecord(id: "2", title: "x", state: "stopped", started: at.addingTimeInterval(5), mode: "dryRun")
    let fresh = TaskRecord(id: "3", title: "scroll down", state: "done", started: at.addingTimeInterval(5), mode: "dryRun")
    #expect(!OnboardingView.firstSuccess([old, failed], since: at))
    #expect(OnboardingView.firstSuccess([old, failed, fresh], since: at))
}

/// A missing Dictation is told on the last page, before he first talks, and only once the question was answered.
@Test func dictationMissingIsToldBeforeHeFirstTalks() {
    #expect(OnboardingView.dictationNote(ready: false) == Talk.noDictation)
    #expect(OnboardingView.dictationNote(ready: true) == nil)
}
