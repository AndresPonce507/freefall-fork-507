import AppKit
import FreefallCore

/// He touched the Mac while a task ran. The brain pauses the task, and from then on his input is reported until the
/// task ends, so the first step after a pause never lands in his work. Only a bump (mouse movement alone, about a
/// second at most) lets the brain go on by itself; anything else is him taking over and the task waits for "continue".
final class Yielding {
    /// The labels the brain gives a paused task: after a bump, and after he took over.
    static let label = "Paused while you use the Mac"
    static let waits = "Paused. Say continue to go on."
    static let expiry = 660.0  // the brain ends a pause after 10 minutes; this is only for a brain that went away
    static let gap = 0.25  // his input is reported at most this often
    static let bumpSpan = 1.0  // movement alone longer than this is him taking over
    static let chain = 0.5  // a stop in the movement shorter than this is the same movement
    static let tick = 0.5

    private(set) var on = false
    /// He touched the Mac and the brain has not said it paused: commands already on their way are stale.
    private(set) var touched = false
    private var paused = false
    /// Tasks the brain says are active: Claude may be thinking with no step in flight, and his input still counts.
    private(set) var live = Set<String>()
    var watching = false
    private var over = false
    private var until = 0.0, told = -1.0, since = 0.0, lastMove = -1.0

    static func isPause(_ label: String) -> Bool { label == Self.label || label == Self.waits }

    func holds(at now: Double) -> Bool { on && now < until }

    func task(_ id: String, state: String) {
        if state == "active" { live.insert(id) } else { live.remove(id) }
    }

    func forgetTasks() { live.removeAll() }

    func keep(at now: Double) {
        on = true
        until = now + Self.expiry
    }

    /// What to tell the brain about his input at `now`: nil when it knows already or was told a moment ago.
    func input(at now: Double, motion: Bool) -> NackScope? {
        keep(at: now)
        touched = !paused
        var long = false
        if motion {
            if now - lastMove > Self.chain { since = now }
            lastMove = now
            long = now - since > Self.bumpSpan
        }
        if over { return nil }
        if !motion || long {
            over = true
            return .userInput
        }
        guard now - told >= Self.gap else { return nil }
        told = now
        return .bump
    }

    /// The brain says the task is paused: nothing is on its way now.
    func pause(at now: Double) {
        keep(at: now)
        paused = true
        touched = false
    }

    /// The brain goes on: what he does counts afresh.
    func goOn() {
        over = false
        paused = false
        touched = false
        told = -1
        lastMove = -1
    }

    /// The brain sent another label: it is alive, and "Thinking" is the one that says it went on.
    func went(_ label: String, at now: Double) {
        if label == "Thinking" { goOn() }
        if on { keep(at: now) }
    }

    func end() {
        on = false
        goOn()
    }
}

extension ClientSession {
    /// He touched the Mac while a task runs: a step that runs ends and nothing stays pressed, and the brain is told
    /// whether it was a bump or he took over. It pauses the task; only a bump lets it go on by itself.
    func yieldToUser(motion: Bool) {
        let was = yielding.on
        let scope = yielding.input(at: clock.now(), motion: motion)
        if busy || !queue.isEmpty || !executor.held.isEmpty {
            halt(nack: scope ?? .bump)
        } else if let scope {
            send(EventType.inputNack, InputNack(scope: scope, cmdIDs: [], released: []))
        }
        if !was { watchYielding() }
    }

    /// Every half second: a brain that went away is forgotten, and a mouse button held still sends no events but is him.
    private func watchYielding() {
        guard !yielding.watching else { return }
        yielding.watching = true
        DispatchQueue.main.asyncAfter(deadline: .now() + Yielding.tick) { [weak self] in
            guard let self else { return }
            yielding.watching = false
            guard yielding.on else { return }
            guard yielding.holds(at: clock.now()) else { return endYielding() }
            if NSEvent.pressedMouseButtons != 0, !busy, executor.held.isEmpty { yieldToUser(motion: false) }
            watchYielding()
        }
    }

    /// The brain says the task is paused: keep hearing him, and show the words it gave.
    func pausedForUser(_ text: String) {
        let was = yielding.on
        yielding.pause(at: clock.now())
        if !was { watchYielding() }
        tap?.watchMotion(true)
        overlay?.model.set(state: .paused, text: text)
    }

    /// The task ended or waits for him: what he does is no longer reported unless a command runs.
    func endYielding() {
        guard yielding.on else { return }
        yielding.end()
        tap?.watchMotion(busy || !executor.held.isEmpty)
    }
}
