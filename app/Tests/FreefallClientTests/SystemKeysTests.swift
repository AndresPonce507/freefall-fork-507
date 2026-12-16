import AppKit
import Testing
@testable import FreefallClient
@testable import FreefallCore

// Fakes only: a RecordingPoster, a made-up speaker and a made-up folder. No key is sent, no sound changes, no picture is taken.
@Suite struct SystemKeysTests {
    /// The output device: a key press moves it by `step` (0: the key does nothing), and a mute press flips `muted`.
    private final class Speaker {
        var reading = VolumeReading(level: 0.5, muted: false)
        var step = 0.0625, flips = true, presses = 0
        func absorb(_ log: [(OSEvent, PostTarget)]) {
            for (e, _) in log.dropFirst(presses) where e.kind == .keyDown {
                switch e.key {
                case "volumeup": reading.level = reading.level.map { min(1, $0 + step) }; reading.muted = reading.muted.map { _ in false }
                case "volumedown": reading.level = reading.level.map { max(0, $0 - step) }
                case "mute": if flips { reading.muted = reading.muted.map { !$0 } }
                default: break
                }
            }
            presses = log.count
        }
    }

    private func rig(_ mode: InputMode = .background, target: String? = nil, speaker: Speaker = Speaker()) -> (Executor, RecordingPoster, Speaker) {
        let poster = RecordingPoster()
        let e = Executor(mode: mode, targetApp: target, poster: poster)
        e.runningPID = { _ in 42 }
        e.frontmostPID = { 42 }
        e.reach.media.volume = { speaker.absorb(poster.log); return speaker.reading }
        e.reach.media.sleep = { _ in }
        return (e, poster, speaker)
    }

    private func press(_ e: Executor, _ keys: String) -> ExecOutcome { e.execute(.press(keys: keys.split(separator: "+").map(String.init)), mapping: nil) }

    @Test func a_system_key_goes_to_the_system_not_to_the_app() throws {
        // In the background an app's keys go to its process; the Mac's own keys never do, and never wait for the app to be in front.
        for (keys, key) in [("volumeup", "volumeup"), ("playpause", "playpause"), ("nexttrack", "nexttrack"), ("cmd+shift+3", "3"), ("f11", "f11"), ("control+up", "up")] {
            let (e, poster, _) = rig()
            let out = press(e, keys)
            #expect(out.ok && out.via == "hid-events", "\(keys): \(out)")
            #expect(!poster.log.isEmpty && poster.log.allSatisfy { $0.1 == .system }, "\(keys) reached the app's process")
            #expect(poster.log.contains { $0.0.kind == .keyDown && $0.0.key == key })
        }
        // Private mode shares one app: the sound is not an app, but music in another app and the whole screen are.
        let (priv, poster, _) = rig(target: "Notes")
        #expect(press(priv, "volumedown").ok)
        let refused = [press(priv, "playpause"), press(priv, "cmd+shift+3"), press(priv, "f11")]
        #expect(refused.allSatisfy { !$0.ok && ($0.error ?? "").hasPrefix("off_target_app") } && poster.log.allSatisfy { $0.0.key == "volumedown" })
        // The event is a system-defined one, subtype 8, with the NX key type up high and 0xa (down) or 0xb (up) in the next byte.
        for (key, type) in [(MediaKey.volumeUp, 0), (.volumeDown, 1), (.mute, 7), (.play, 16), (.next, 17), (.previous, 18)] {
            let down = try #require(key.event(down: true)), up = try #require(key.event(down: false))
            #expect(down.type == .systemDefined && down.subtype.rawValue == 8 && down.data1 == (type << 16) | 0xa00)
            #expect(up.data1 == (type << 16) | 0xb00 && down.cgEvent != nil)
        }
    }

    @Test func a_change_that_did_not_happen_is_said() {
        // At the end of its range: said, and no key is sent. Muted, "volume up" is a change (it unmutes).
        let top = Speaker(), zero = Speaker(), muted = Speaker()
        top.reading.level = 1
        zero.reading.level = 0
        muted.reading.muted = true
        let (a, pa, _) = rig(speaker: top), (b, pb, _) = rig(speaker: zero), (c, _, _) = rig(speaker: muted)
        #expect(press(a, "volumeup").observed["reply"] == "Already at the top" && press(a, "volumeup").ok && pa.log.isEmpty)
        #expect(press(b, "volumedown").observed["reply"] == "Already at zero" && pb.log.isEmpty)
        let unmuted = press(c, "volumeup")
        #expect(unmuted.ok && muted.reading.muted == false && muted.reading.level == 0.5625)
        // A key the speaker ignored: no_effect and one plain sentence, whichever way it went.
        let deaf = Speaker()
        deaf.step = 0
        deaf.flips = false
        let (d, _, _) = rig(speaker: deaf)
        for keys in ["volumeup", "volumedown", "muteon"] {
            let out = press(d, keys)
            #expect(!out.ok && (out.error ?? "").hasPrefix("no_effect: ") && !(out.error ?? "").contains("\n"), "\(keys): \(out)")
        }
        // Mute reads the state first: never a blind toggle, and a state it cannot read gets no key.
        let (m, pm, spk) = rig()
        #expect(press(m, "muteoff").observed["reply"] == "Already unmuted" && pm.log.isEmpty)
        #expect(press(m, "muteon").ok && spk.reading.muted == true && pm.log.filter { $0.0.kind == .keyDown }.count == 1)
        #expect(press(m, "muteon").observed["reply"] == "Already muted" && pm.log.count == 2)
        let hdmi = Speaker()
        hdmi.reading = VolumeReading(level: nil, muted: nil)
        let (h, ph, _) = rig(speaker: hdmi)
        #expect(["volumeup", "muteon"].allSatisfy { !press(h, $0).ok } && ph.log.isEmpty)
        // Play and pause cannot be read back: ok, and it says it was not checked.
        #expect(press(m, "playpause").ok && press(m, "playpause").observed["checked"] == "unchecked")
    }

    @Test func a_screenshot_is_saved_as_his_mac_does_it() {
        var spot = ScreenshotSpot()
        spot.home = "/Users/a"
        spot.isFolder = { $0 == "/Users/a/Desktop" || $0 == "/Users/a/Shots" }
        #expect(spot.folder == "/Users/a/Desktop")  // nothing set: the Desktop
        spot.location = { "~/Shots" }
        #expect(spot.folder == "/Users/a/Shots")  // his own folder, ~ and all
        spot.location = { "/gone" }
        #expect(spot.folder == "/Users/a/Desktop")  // not there: macOS falls back to the Desktop
        spot.location = { "~/Shots" }
        // A picture arrives on the third look; the dot-file macOS writes first is not it.
        var looks = 0
        spot.names = { _ in looks += 1; return looks < 3 ? ["old.png", ".Screenshot temp"] : ["old.png", ".Screenshot temp", "Screenshot 1.png"] }
        let (e, poster, _) = rig()
        e.reach.media.screenshots = spot
        let saved = press(e, "cmd+shift+3")
        #expect(saved.ok && saved.observed["saved"] == "Screenshot 1.png" && poster.log.allSatisfy { $0.1 == .system })
        // Nothing arrived: with the thumbnail off the file is written at once, so it did not happen; with it on, the file may still be coming.
        spot.names = { _ in ["old.png"] }
        spot.thumbnail = { false }
        e.reach.media.screenshots = spot
        let none = press(e, "cmd+shift+3")
        #expect(!none.ok && (none.error ?? "").hasPrefix("no_effect: "))
        spot.thumbnail = { true }
        e.reach.media.screenshots = spot
        #expect(press(e, "cmd+shift+3").observed["checked"] == "unchecked")
        spot.target = { "clipboard" }  // saved to the clipboard: there is no file to look for, even with the thumbnail off
        spot.thumbnail = { false }
        e.reach.media.screenshots = spot
        #expect(press(e, "cmd+shift+3").observed["checked"] == "unchecked")
    }
}
