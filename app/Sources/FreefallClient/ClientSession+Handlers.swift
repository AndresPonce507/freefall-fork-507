import AppKit
import Foundation
import FreefallCore

/// Incoming events: one small handler per event type, looked up by name.
extension ClientSession {
    typealias EventHandler = (ClientSession) -> (Envelope) -> Void

    static let eventHandlers: [String: EventHandler] = [
        EventType.sessionCreated: onSessionCreated,
        EventType.labelUpdated: onLabelUpdated,
        EventType.commands: onCommands,
        EventType.safetyStarted: onSafety,
        EventType.safetyFinished: onSafety,
        EventType.confirmRequest: onConfirmRequest,
        EventType.inkDraw: onInkDraw,
        EventType.say: onSay,
        EventType.taskUpdated: onTaskUpdated,
        EventType.axQuery: onAXQuery,
        EventType.companionAim: onCompanionAim,
        EventType.clockReport: onClockReport,
        EventType.error: onError,
    ]

    func handle(_ env: Envelope) {
        guard handshake.allowsTraffic || env.type == EventType.sessionCreated else { return }
        guard let handler = Self.eventHandlers[env.type] else {
            events.log("unhandled event \(env.type)")
            return
        }
        handler(self)(env)
    }

    func onSessionCreated(_ env: Envelope) {
        guard proven(env) else { return }
        if let c = try? env.payload(SessionCreated.self) {
            sessionID = c.session
            front.passwordApps = c.password_apps
            events.connected(c)
        }
    }

    func onLabelUpdated(_ env: Envelope) {
        if let l = try? env.payload(LabelUpdated.self) {
            if l.label != "Waiting for you" { overlay?.model.dropConfirm() }  // the engine's own word: its question is over
            if l.label == "Paused" || l.label == "Listening" { halt(nack: nil) }
            if Yielding.isPause(l.label) {
                pausedForUser(l.label)
            } else {
                if l.label == "Waiting for you" { endYielding() } else { yielding.went(l.label, at: clock.now()) }
                overlay?.model.setLabel(l.label, detail: l.detail)
            }
            events.label(l)
        }
    }

    func onCommands(_ env: Envelope) {
        if let c = try? env.payload(CommandsEvent.self) {
            if yielding.touched { return events.log("dropped \(c.cmds.count) commands: he touched the Mac before they came") }
            queue += c.cmds.map { var w = $0; if w.frame_seq == nil { w.frame_seq = c.frame_seq }; return w }
            pump()
        }
    }

    func onSafety(_ env: Envelope) {
        if let s = try? env.payload(SafetyEvent.self) {
            events.safety(s, env.type == EventType.safetyFinished)
            if s.outcome == "block" { overlay?.model.showError(s.reason.map { String($0.prefix(40)) } ?? "Blocked for safety") }
        }
    }

    func onConfirmRequest(_ env: Envelope) {
        if let r = try? env.payload(ConfirmRequest.self) { confirm(r) }
    }

    func onInkDraw(_ env: Envelope) {
        if let i = try? env.payload(InkDraw.self) { ink(i) }
    }

    func onSay(_ env: Envelope) {
        if let s = try? env.payload(SayEvent.self) { say(s.text) }
    }

    func onTaskUpdated(_ env: Envelope) {
        if let t = try? env.payload(TaskUpdated.self) {
            yielding.task(t.task_id, state: t.state)
            let note = cues.task(t.task_id, state: t.ignored ? "ignored" : t.state)
            if t.state == "done", !t.ignored, overlay?.model.state != .error {
                overlay?.model.set(state: .done)
                if let note { tones(note) }
            }
            events.task(t)
            if t.state == "done", !t.ignored { readBackEdit() }
        }
    }

    func onAXQuery(_ env: Envelope) {
        if let q = try? env.payload(AXQuery.self) { answerAX(q) }
    }

    func onCompanionAim(_ env: Envelope) {
        if let a = try? env.payload(CompanionAim.self) { overlay?.model.aim(at: front.aimPoint(a)) }
    }

    func onClockReport(_ env: Envelope) {
        if let c = try? env.payload(ClockReport.self) { events.clock(c) }
    }

    func onError(_ env: Envelope) {
        if let e = try? env.payload(ErrorEvent.self) {
            overlay?.model.showError("Needs attention")  // the pill is a few letters; the sentence goes in the bubble
            overlay?.model.say(e.message)
            if !stopped {  // after his Stop nothing sounds: it did not fail, he ended it
                let cue = cues.failure(e, voice: speaker != nil)
                if let line = cue.say { speaker?.speak(line) }
                if let tone = cue.tone { tones(tone) }
            }
            events.error(e)
        }
    }

    func confirm(_ r: ConfirmRequest) {
        if let o = overlay {
            o.model.sessionLive = { [weak self] in self.map { $0.connection.isOpen && !$0.stopped } ?? false }
            o.model.deaf = { [weak self] in self?.speaker?.speaking == true }
            o.model.onCountdown = { [weak self] words in
                guard let self, !self.stopped else { return }
                speaker?.stop()  // an earlier line would keep the microphone deaf through the count
                speaker?.speak(words)
            }
            o.model.chime = Earcons.chime
            o.model.requestConfirm(id: r.confirm_id, summary: r.summary, countdown: r.countdown_s, auto: r.auto == true, detail: r.detail ?? "")
        } else {
            let ok = config.autoConfirm ?? false
            events.log("confirmation \(ok ? "approved" : "denied") by --confirm policy")
            send(EventType.confirmReply, ConfirmReply(confirmID: r.confirm_id, approved: ok))
        }
    }

    func ink(_ i: InkDraw) {
        guard let o = overlay, let m = latest else { return }
        let x = i.params["x"]?.double ?? 0, y = i.params["y"]?.double ?? 0
        let w = i.params["w"]?.double ?? i.params["r"].map { ($0.double ?? 10) * 2 } ?? 40
        let h = i.params["h"]?.double ?? w
        let a = m.toGlobal(x, y), b = m.toGlobal(x + w, y + h)
        let color = Theme.Palette.canopy
        o.model.draw(.init(shape: i.shape, rect: CGRect(x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y), color: color,
                           until: BuddyModel.now + Double(i.ttl_ms ?? 1200) / 1000, text: i.params["text"]?.string,
                           clip: inkClip(m)))
    }

    /// A `say` line: the bubble and the voice.
    func say(_ text: String) {
        overlay?.model.say(text)
        if !stopped { speaker?.speak(text); cues.spoke() }
        events.say(text)
    }

    /// `readback`: the draft in his focused field is spoken here, with the window's name first. Only its length goes back to the engine.
    /// A password app or a secure field is refused; no text field, or no voice, leaves it to the old way (Claude reads the screen).
    func readBackDraft() -> ExecOutcome {
        guard let app = front.resolve(), !Selection.isPasswordApp(app.name, front.passwordApps) else {
            return ExecOutcome(ok: false, error: "readback_refused: a password app is in front", via: "none")
        }
        let field = readBack.field(app.pid)
        if field.secure { return ExecOutcome(ok: false, error: "readback_refused: a password field is focused", via: "none") }
        guard let speaker, let draft = field.text, !draft.isEmpty else {
            return ExecOutcome(ok: false, error: "readback_no_text: nothing to read aloud here", via: "none")
        }
        speaker.speak("To \(front.readTitle(app) ?? app.name):")
        speaker.speak(ReadBack.whole(draft))
        cues.spoke()
        readBack.remember(pid: app.pid, field: field, draft: draft)
        return ExecOutcome(ok: true, via: "ax-read", postedAt: clock.now(), observed: ["read": "\(draft.count) characters"])
    }

    /// A request ended: if he just heard this draft, only the sentence that changed is spoken.
    func readBackEdit() {
        guard !stopped, let speaker, let app = front.resolve(), readBack.armed(pid: app.pid), !Selection.isPasswordApp(app.name, front.passwordApps) else { return }
        let field = readBack.field(app.pid)
        guard !field.secure, let draft = field.text, let line = readBack.afterEdit(pid: app.pid, field: field, draft: draft) else { return }
        speaker.speak(line)
        cues.spoke()
    }
}
