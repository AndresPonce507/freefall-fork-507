import Foundation
import FreefallClient

/// What the app does when the engine stops by itself, and when the Mac sleeps or locks.
extension AppState {
    /// Every failure Talk reports is the microphone's, except the engine's loss, which `engineLost` lists itself.
    func issueNoting(_ t: Talk) -> Talk {
        let told = t.onError
        t.onError = { [weak self] why in
            if let self, !tellingEngineLost { issues.note(.notHeard, why) }
            told(why)
        }
        return t
    }

    func watchEngine() {
        sleepWatch = SleepWatch { [weak self] in self?.stopForSleep() }
        care.onEvent = { [weak self] in self?.engineEvent($0) }
    }

    /// An engine he runs himself, or ours while it still runs.
    static let engineGaveUp = "Freefall's engine keeps stopping. Open Freefall's menu and press Retry."

    var engineAlive: Bool { brain.process == nil || brain.running }

    /// Like Esc twice, whether or not the engine answers.
    func stopForSleep() {
        stop()
    }

    /// The one sentence he reads when a question, a task or the microphone was up; the question is never answered for him.
    func engineLost() {
        // Read before anything is cleared: the drop handler marks the status unreachable first, and menuBarActivity hides the label then.
        let up = MenuBarActivity(label: label, microphoneOpen: false).taskUp || [.thinking, .waiting].contains(overlay.model.state)
        overlay.model.dropConfirm()  // a question on the pill would hide the sentence
        issues.note(.engineDown, "Freefall's engine stopped.")
        tellingEngineLost = true
        talk.engineLost(taskUp: up)
        tellingEngineLost = false
        label = .idle
        endTasks()
    }

    /// The engine is gone, so no task of it runs any more: end the rows and let the microphone close.
    func endTasks() {
        guard current != nil else { return }
        tasks = TaskBook.healed(tasks)
        HistoryStore.saveInBackground(tasks)
        talk.taskEnded()
    }

    func engineEvent(_ event: EngineCare.Event) {
        switch event {
        case .restart:
            engineLost()
            stop()  // the running task is over
            connect()  // starts the engine again, then opens the session
            brainNote = nil
        case .running(let note):
            brainNote = note
        case .gaveUp(let why):
            connectionAttempt = UUID()  // a start under way is stale now
            pendingText.removeAll()
            dropListening()
            overlay.model.dropConfirm()  // a question is never answered, least of all to a dead engine
            session?.close()
            session = nil
            status = .unreachable(why)
            brainNote = why
            failPending(why)
            label = .idle
            endTasks()
            issues.note(.engineDown, why)
            talkError = Self.engineGaveUp
            overlay.model.set(state: .idle)
            overlay.model.say(Self.engineGaveUp)
        }
    }
}
