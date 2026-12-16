import Foundation
import FreefallCore

/// The Mac's own keys: volume, mute, music, a screenshot, the desktop. macOS takes them before any app does, so a key sent to an app's
/// process does nothing for them; they go to the system tap whatever mode or app is in front, and where the Mac shows a change the
/// step looks for it (`observed`), as a scroll does. A change that did not happen fails with `no_effect`; what cannot be seen says
/// `checked: unchecked` and claims nothing more.
extension Executor {
    /// nil for any press that is an app's key, and in dry-run (its events are only recorded) and Guide (it never acts).
    func systemPress(_ keys: [String]) -> ExecOutcome? {
        guard mode == .drive || mode == .background, let press = SystemPress(keys) else { return nil }
        if let app = targetApp, press.reachesOtherApps {
            return ExecOutcome(ok: false, error: "off_target_app: Private mode only acts in \(app)", via: "none")
        }
        var held = held
        let real = keys.map { $0.hasPrefix("mute") ? "mute" : $0 }
        guard let planned = try? EventPlanner.plan(.press(keys: real), mapping: nil, held: &held) else {
            return ExecOutcome(ok: false, error: "bad_command: cannot plan \(real)", via: "none")
        }
        switch press {
        case .sound(let key): return sound(planned, key, mute: nil)
        case .mute(let on): return sound(planned, .mute, mute: on)
        case .screenshot: return screenshot(planned)
        case .screenshotTool, .music, .desktop, .missionControl: return posted(planned, observed: ["checked": "unchecked"])
        }
    }

    /// Posts to the system; the outcome is the failure, or nil when it went out.
    private func post(_ planned: [OSEvent]) -> ExecOutcome? {
        do {
            try postAll(planned, to: .system)
            return nil
        } catch {
            return ExecOutcome(ok: false, error: "\(error)", via: "hid-events", planned: planned)
        }
    }

    private func posted(_ planned: [OSEvent], observed: [String: String]) -> ExecOutcome {
        let t = clock.now()
        return post(planned) ?? ExecOutcome(ok: true, via: "hid-events", postedAt: t, observed: observed, planned: planned)
    }

    /// Volume and mute: the default output device is read before and after (read only). `mute` is what he wants (on or off), nil for volume.
    private func sound(_ planned: [OSEvent], _ key: MediaKey, mute: Bool?) -> ExecOutcome {
        let env = reach.media, before = env.volume()
        guard before.level != nil, mute == nil || before.muted != nil else {
            return ExecOutcome(ok: false, error: "no_effect: This sound output has no volume Freefall can change.", via: "none")
        }
        if let said = Self.alreadyThere(key, mute, before) {
            return ExecOutcome(ok: true, via: "none", postedAt: clock.now(), observed: ["changed": "no", "reply": said])
        }
        if let failed = post(planned) { return failed }
        let t = clock.now()
        var after = before, waited = 0.0
        repeat {
            env.sleep(env.poll)
            waited += env.poll
            after = env.volume()
        } while !Self.changed(before, after, mute) && waited < env.settle
        guard Self.changed(before, after, mute) else {
            let said = mute.map { $0 ? "It did not mute." : "It did not unmute." } ?? "The volume did not change."
            return ExecOutcome(ok: false, error: "no_effect: \(said)", via: "hid-events", observed: ["changed": "no"], planned: planned)
        }
        return ExecOutcome(ok: true, via: "hid-events", postedAt: t, observed: ["changed": "yes", "volume": "\(Int(((after.level ?? 0) * 100).rounded()))"],
                           planned: planned)
    }

    static func alreadyThere(_ key: MediaKey, _ mute: Bool?, _ now: VolumeReading) -> String? {
        switch (key, mute) {
        case (.volumeUp, _) where now.muted != true && (now.level ?? 0) >= 0.999: return "Already at the top"
        case (.volumeDown, _) where (now.level ?? 1) <= 0.001: return "Already at zero"
        case (.mute, true?) where now.muted == true: return "Already muted"
        case (.mute, false?) where now.muted == false: return "Already unmuted"
        default: return nil
        }
    }

    /// Mute: it is the state he asked for. Volume: the level moved or the mute let go (volume up on a muted Mac unmutes).
    static func changed(_ before: VolumeReading, _ after: VolumeReading, _ mute: Bool?) -> Bool {
        if let mute { return after.muted == mute }
        return abs((after.level ?? 0) - (before.level ?? 0)) > 0.0005 || after.muted != before.muted
    }

    /// cmd+shift+3: a new file in the folder macOS saves to, for at most `shotSettle` seconds. With the floating thumbnail on, macOS
    /// writes the file only when the thumbnail goes (about 5 s), so a file not there yet proves nothing: unchecked, never "done".
    private func screenshot(_ planned: [OSEvent]) -> ExecOutcome {
        let env = reach.media, spot = env.screenshots, before = Set(spot.names(spot.folder))
        let t = clock.now()
        if let failed = post(planned) { return failed }
        var waited = 0.0
        while spot.toFile && waited < env.shotSettle {
            env.sleep(env.poll)
            waited += env.poll
            if let name = spot.arrived(since: before).first {
                return ExecOutcome(ok: true, via: "hid-events", postedAt: t, observed: ["saved": name], planned: planned)
            }
        }
        if !spot.toFile || spot.thumbnail() {
            return ExecOutcome(ok: true, via: "hid-events", postedAt: t, observed: ["checked": "unchecked"], planned: planned)
        }
        return ExecOutcome(ok: false, error: "no_effect: No screenshot was saved.", via: "hid-events", observed: ["saved": "no"], planned: planned)
    }
}
