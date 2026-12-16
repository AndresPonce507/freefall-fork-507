import AppKit
import Foundation
import FreefallCore

extension ClientSession {
    // MARK: - Commands

    /// Run queued commands one at a time; acknowledge each.
    func pump() {
        guard inFlight == nil, !queue.isEmpty else { return }
        let cmd = queue.removeFirst()
        inFlight = cmd
        busy = true
        guard let backend = backend(for: cmd) else {
            finish(cmd, ExecOutcome(ok: false, error: "mode_unavailable", via: "none"))
            return
        }
        let ticket = generation
        let mapping = cmd.frame_seq.flatMap { frames[$0] } ?? latest
        let parsed = CommandParser.parse(cmd.line, width: mapping?.shotW, height: mapping?.shotH)
        guard let command = parsed?.command else {
            finish(cmd, ExecOutcome(ok: false, error: "bad_command: \(Self.rejection(parsed))", via: "none"))
            return
        }
        if command.element != nil {
            runElement(cmd, command, backend: backend, ticket: ticket)
            return
        }
        if isStale(command, cmd) {
            finish(cmd, ExecOutcome(ok: false, error: "stale_target", via: "none"))
            return
        }
        if runReadBack(cmd, command, backend) { return }
        // Never block the serial input queue (and therefore Stop) on a wait.
        if case .wait(let ms) = command {
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(ms)) { [weak self] in
                guard let self, self.generation == ticket else { return }
                self.finish(cmd, ExecOutcome(ok: true, via: "noop", postedAt: self.clock.now()))
            }
            return
        }
        if command.isShow {
            // Point and ink: the executor checks the mode (and posts nothing),
            // then the overlay shows it; the ack does not wait for the flight.
            let out = backend.execute(command, mapping: mapping)
            if out.ok { show(command, mapping: mapping, outcome: out) }
            finish(cmd, out)
            return
        }
        // The Drop flies to the target first; the action fires on landing.
        var target: CGPoint?
        if let pt = command.point, let m = mapping {
            let g = m.toGlobal(Double(pt.x), Double(pt.y))
            target = CGPoint(x: g.x, y: g.y)
        }
        let run = { [weak self] in
            guard let self, self.generation == ticket else { return }
            self.lockOn(command, at: target)
            if case .open = command { backend.openStop.arm() }
            self.work.async {
                guard self.generation == ticket else { return }
                let out = backend.execute(command, mapping: mapping)
                DispatchQueue.main.async {
                    if self.generation == ticket { self.finish(cmd, out) }
                }
            }
        }
        if let o = overlay, let t = target, config.flyBeforeActing {
            o.model.fly(to: t) { run() }
        } else {
            run()
        }
    }

    static func rejection(_ line: ParsedLine?) -> String {
        if case .rejected(let r)? = line?.result { return r }
        return "unparsed"
    }

    /// `readback` is spoken here on the main queue, where the read-back memory lives. Guide never acts, so it keeps the executor's refusal.
    func runReadBack(_ cmd: WireCommand, _ command: Command, _ backend: Executor) -> Bool {
        guard case .readBack = command, backend.mode != .guide else { return false }
        finish(cmd, readBackDraft())
        return true
    }

    /// The screen changed around the point a command was aimed at since its picture. A scroll aims at no button, and the page is
    /// still moving from the last one: a changed screen never makes it stale.
    func isStale(_ command: Command, _ cmd: WireCommand) -> Bool {
        if case .scroll = command { return false }
        guard let pt = command.point else { return false }
        return history.isStale(seq: cmd.frame_seq, now: clock.now(), point: pt)
    }

    /// What the brain gets for one command: `error` and `observed` only,
    /// never `localNote`.
    /// `press #N` and friends: resolve N in the table the brain named, then
    /// re-read and act on the executor's queue (never on the main thread).
    func runElement(_ cmd: WireCommand, _ command: Command, backend: Executor, ticket: UUID) {
        if let ref = cmd.element, let word = front.word(table: ref.table, n: ref.n) {
            return runWord(cmd, command, word, backend: backend, ticket: ticket)
        }
        guard let ref = cmd.element, ref.n == command.element, let entry = front.entry(table: ref.table, n: ref.n) else {
            // An unknown or dropped table: the brain replans on a newer one.
            finish(cmd, ExecOutcome(ok: false, error: "stale_target", via: "none"))
            return
        }
        let mapping = latest
        let inFront = config.targetApp == nil ? front.currentApp()?.pid : nil
        let mayMove = front.isOnlyOne(entry, n: ref.n, table: ref.table)
        let seen = entry.snapshot.visible ?? entry.snapshot.frame
        let run = { [weak self] in
            guard let self, self.generation == ticket else { return }
            if !command.isShow, seen.count == 4 { self.lockOn(CGRect(x: seen[0], y: seen[1], width: seen[2], height: seen[3])) }
            self.work.async {
                guard self.generation == ticket else { return }
                let out = backend.executeElement(command, node: entry.ref, expected: entry.snapshot, mapping: mapping, front: inFront,
                                                live: { self.generation == ticket }, mayMove: mayMove)
                DispatchQueue.main.async {
                    guard self.generation == ticket else { return }
                    if out.ok, command.isShow { self.show(command, mapping: mapping, outcome: out) }
                    self.finish(cmd, out)
                }
            }
        }
        if let o = overlay, let c = entry.snapshot.center, config.flyBeforeActing, !command.isShow {
            o.model.fly(to: CGPoint(x: c.x, y: c.y)) { run() }
        } else {
            run()
        }
    }

    /// `press #N` on a word read off the screen: a plain click on the middle of the word, refused like any click when the
    /// screen around it changed since the picture, or when its app is no longer in front. A word is never a field.
    func runWord(_ cmd: WireCommand, _ command: Command, _ word: WordTarget, backend: Executor, ticket: UUID) {
        func refuse(_ why: String) { finish(cmd, ExecOutcome(ok: false, error: why, via: "none")) }
        guard case .pressElement = command else { return refuse("bad_command: a word read off the screen can only be pressed") }
        if history.isStale(seq: word.seq, now: clock.now(), point: (word.x, word.y)) { return refuse("stale_target") }
        let click = Command.click(x: word.x, y: word.y, button: .left, count: 1)
        let g = word.mapping.toGlobal(Double(word.x), Double(word.y))
        let run = { [weak self] in
            guard let self, self.generation == ticket else { return }
            self.lockOn(CGRect(x: g.x, y: g.y, width: 0, height: 0))
            self.work.async {
                let front = backend.frontmostPID()
                let why = front != word.pid && front != backend.ownPID ? "the app is no longer in front"
                    : WordsJoin.onWindow(word.probes, of: word.pid, backend.ownerAt) ? nil : "the word is not wholly on its app's window"
                guard self.generation == ticket else { return }
                let out = why.map { ExecOutcome(ok: false, error: "off_target_element: \($0)", via: "none") } ?? backend.execute(click, mapping: word.mapping)
                DispatchQueue.main.async { if self.generation == ticket { self.finish(cmd, out) } }
            }
        }
        if let o = overlay, config.flyBeforeActing { o.model.fly(to: CGPoint(x: g.x, y: g.y)) { run() } } else { run() }
    }

    /// Brackets close on the place an action fires, from the element's own frame or the point it clicks.
    private func lockOn(_ target: CGRect) { overlay?.model.lockOn(target) }

    /// A scroll presses nothing: no brackets.
    private func lockOn(_ command: Command, at point: CGPoint?) {
        if case .scroll = command { return }
        if let p = point { lockOn(CGRect(x: p.x, y: p.y, width: 0, height: 0)) }
    }

    func commandResult(_ cmd: WireCommand, _ out: ExecOutcome) -> CommandResult {
        var obs = out.observedJSON
        if case .object(var o) = obs, !out.planned.isEmpty, config.mode == .dryRun {
            o["planned"] = .array(out.planned.prefix(12).map { .string($0.describe) })
            obs = .object(o)
        }
        return CommandResult(cmdID: cmd.cmd_id, ok: out.ok, at: out.postedAt ?? clock.now(), error: out.error, observed: obs)
    }

    func finish(_ cmd: WireCommand, _ out: ExecOutcome) {
        guard inFlight?.cmd_id == cmd.cmd_id else { return }  // NACKed meanwhile
        inFlight = nil
        busy = !queue.isEmpty
        send(EventType.commandResults, CommandResults(results: [commandResult(cmd, out)]))
        // The local note may name another app: log and show it, never send it.
        // While the model may see Freefall the pill can land in a frame, so
        // it then shows the error without the name.
        if let note = out.localNote {
            events.log("cmd \(cmd.cmd_id): \(note)")
            if let o = overlay { o.model.showError(o.visibleToCapture ? "Blocked by another app" : note) }
        }
        capturer?.burst()
        events.commandDone(cmd, out)
        if !queue.isEmpty {
            DispatchQueue.main.async { [weak self] in self?.pump() }
        }
    }
}
