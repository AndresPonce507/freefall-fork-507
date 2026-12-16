import Foundation
import FreefallCore

/// The app a task is acting on, and when a line last used it.
struct TaskApp {
    var pid: pid_t
    var at: Double
}

/// Whether a field held the typed text right after the typing. Never the text itself.
enum Exact: String { case yes, no, unknown }

extension Command {
    /// Keys and text with no point: they land wherever the focus is.
    var isKeyed: Bool {
        switch self {
        case .type, .press, .hold: return true
        default: return false
        }
    }
}

extension Executor {
    /// A task that has done nothing for this long is over: its next line starts a new one.
    static let taskIdleSeconds = 30.0

    static func observed(_ exact: Exact?) -> [String: String] { exact.map { ["exact": $0.rawValue] } ?? [:] }

    /// With no target app, keys and typing stay in the app the task acts on (the first it acted on or opened, then the last it
    /// clicked). Once he has moved to another app they are refused, so nothing is typed into his own draft. A `done`, a stop and
    /// `taskIdleSeconds` of nothing end the task.
    func enterTask(_ cmd: Command, pid: pid_t, cursor: CGPoint?) -> String? {
        guard targetApp == nil else { return nil }
        let now = clock.now()
        if let t = taskApp, now - t.at > Self.taskIdleSeconds { taskApp = nil }
        if cursor == nil, cmd.isKeyed, let t = taskApp, t.pid != pid {
            return "off_target_app: the app this task was using is no longer in front, so keys would reach another app; "
                + "open it again to bring it forward"
        }
        taskApp = TaskApp(pid: cursor == nil ? (taskApp?.pid ?? pid) : pid, at: now)
        return nil
    }

    /// Lines that post no input: speech, notes, tasks, a wait, a look. A `done` ends the task's app.
    func withoutInput(_ cmd: Command, planned: [OSEvent], cursor: CGPoint?) -> ExecOutcome? {
        switch cmd {
        case .say, .done, .note, .taskAdd, .taskActivate, .taskDone:
            if case .done = cmd { taskApp = nil }
            return ExecOutcome(ok: true, via: "noop", postedAt: clock.now(), planned: planned)
        case .wait(let ms):
            usleep(useconds_t(max(0, ms)) * 1000)
            return ExecOutcome(ok: true, via: "noop", postedAt: clock.now(), planned: planned)
        case .inspect:
            guard let p = cursor, let pid = targetPID(at: p) else { return noTarget(cursor, planned: planned, cursor: cursor) }
            let node = AXNode.application(pid: pid).element(at: p)
            return ExecOutcome(ok: true, via: "ax-read", postedAt: clock.now(), observed: node?.summary ?? [:], planned: planned, cursor: cursor)
        default:
            return nil
        }
    }

    /// Drive keys: refused when they would reach the wrong app; plain typing goes through the focused field first (checked, no
    /// autocorrect), by keys only when the field will not take it.
    func driveKeys(_ cmd: Command, planned: [OSEvent], cursor: CGPoint?) -> ExecOutcome? {
        guard planned.contains(where: { $0.kind == .keyDown || $0.kind == .unicode }) else { return nil }
        if let why = driveKeyRefusal() { return ExecOutcome(ok: false, error: why, via: "none", planned: planned, cursor: cursor) }
        guard case .type(let text) = cmd, preferAX, held.isEmpty, let pid = frontmostPID(), let field = typing.field(pid) else { return nil }
        return axType(text, field: field, planned: planned)
    }
}
