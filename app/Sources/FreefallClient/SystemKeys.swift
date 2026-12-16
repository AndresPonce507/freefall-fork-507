import AppKit
import CoreAudio
import Foundation
import FreefallCore

/// A key of the Mac's own keyboard that belongs to the system, not to an app: sound and music. It goes out as a system-defined event
/// (NSEvent subtype 8, NX_KEYTYPE_*) to the system tap, whatever app is in front: a key sent to one app's process does nothing for them.
enum MediaKey: Int {
    case volumeUp = 0, volumeDown = 1, mute = 7, play = 16, next = 17, previous = 18

    private static let names: [String: MediaKey] = ["volumeup": .volumeUp, "volumedown": .volumeDown, "mute": .mute, "playpause": .play,
                                                    "nexttrack": .next, "previoustrack": .previous]

    init?(named key: String) {
        guard let found = Self.names[key] else { return nil }
        self = found
    }

    /// The event one press of the key makes, going down (0xa) or up (0xb), as the system reads it back.
    func event(down: Bool) -> NSEvent? {
        let state = down ? 0xa : 0xb
        return NSEvent.otherEvent(with: .systemDefined, location: .zero, modifierFlags: NSEvent.ModifierFlags(rawValue: UInt(state << 8)),
                                  timestamp: 0, windowNumber: 0, context: nil, subtype: 8, data1: (rawValue << 16) | (state << 8), data2: -1)
    }

    func post(down: Bool) throws {
        guard let cg = event(down: down)?.cgEvent else { throw PostError.createFailed("media key") }
        cg.setIntegerValueField(.eventSourceUserData, value: Freefall.eventTag)
        cg.post(tap: .cghidEventTap)
    }
}

/// What a `press` is when macOS takes it before any app does, or when it is no key of an app at all.
enum SystemPress: Equatable {
    case sound(MediaKey)
    case mute(on: Bool)  // `muteon` / `muteoff`: mute is pressed only when that changes it, never as a blind toggle
    case music(MediaKey)
    case screenshot  // cmd+shift+3: the whole screen, saved to a file
    case screenshotTool  // cmd+shift+4 and 5: a crosshair or the panel waits for him
    case desktop  // f11
    case missionControl  // control+up

    init?(_ keys: [String]) {
        let set = Set(keys)
        switch (keys.count, set) {
        case (1, ["muteon"]): self = .mute(on: true)
        case (1, ["muteoff"]): self = .mute(on: false)
        case (3, ["cmd", "shift", "3"]): self = .screenshot
        case (3, ["cmd", "shift", "4"]), (3, ["cmd", "shift", "5"]): self = .screenshotTool
        case (1, ["f11"]): self = .desktop
        case (2, ["control", "up"]): self = .missionControl
        default:
            guard keys.count == 1, let key = MediaKey(named: keys[0]) else { return nil }
            self = [.volumeUp, .volumeDown, .mute].contains(key) ? .sound(key) : .music(key)
        }
    }

    /// Acts beyond the one app Private mode shares: what plays in another app, or the whole screen.
    var reachesOtherApps: Bool {
        if case .sound = self { return false }
        if case .mute = self { return false }
        return true
    }
}

/// The default output device's sound, read only. `level` nil: it has no volume Freefall can change (an HDMI display); `muted` nil: it
/// does not say.
struct VolumeReading: Equatable {
    var level: Double?
    var muted: Bool?

    static func live() -> VolumeReading {
        var device = AudioObjectID(kAudioObjectUnknown), size = UInt32(MemoryLayout<AudioObjectID>.size)
        var out = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice, mScope: kAudioObjectPropertyScopeGlobal,
                                             mElement: kAudioObjectPropertyElementMain)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &out, 0, nil, &size, &device) == noErr,
              device != kAudioObjectUnknown else { return VolumeReading() }
        var reading = VolumeReading()
        if let v: Float32 = read(device, 0x766D_7663) { reading.level = Double(v) }  // 'vmvc': the virtual main volume
        if let m: UInt32 = read(device, kAudioDevicePropertyMute) ?? read(device, kAudioDevicePropertyMute, element: 1) {
            reading.muted = m != 0
        }
        return reading
    }

    /// A value the device lets Freefall change (so one it can really move), else nil.
    private static func read<T: Numeric>(_ device: AudioObjectID, _ selector: AudioObjectPropertySelector, element: UInt32 = 0) -> T? {
        var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioDevicePropertyScopeOutput, mElement: element)
        var can = DarwinBoolean(false), value = T.zero, size = UInt32(MemoryLayout<T>.size)
        guard AudioObjectHasProperty(device, &address), AudioObjectIsPropertySettable(device, &address, &can) == noErr, can.boolValue,
              AudioObjectGetPropertyData(device, &address, 0, nil, &size, &value) == noErr else { return nil }
        return value
    }
}

/// Where macOS puts a screenshot and whether it waits for the floating thumbnail first: what `com.apple.screencapture` says, read only.
struct ScreenshotSpot {
    var location: () -> String? = { Self.preference("location") as? String }
    var target: () -> String? = { Self.preference("target") as? String }
    var thumbnail: () -> Bool = { (Self.preference("show-thumbnail") as? Bool) ?? true }
    var names: (String) -> [String] = { (try? FileManager.default.contentsOfDirectory(atPath: $0)) ?? [] }
    var isFolder: (String) -> Bool = { var dir: ObjCBool = false; return FileManager.default.fileExists(atPath: $0, isDirectory: &dir) && dir.boolValue }
    var home = NSHomeDirectory()

    static func preference(_ key: String) -> Any? { CFPreferencesCopyAppValue(key as CFString, "com.apple.screencapture" as CFString) }

    /// The folder: his `location` (a leading ~ is his home), else the Desktop, as macOS falls back when it is not there.
    var folder: String {
        let desktop = home + "/Desktop"
        guard let set = location(), !set.isEmpty else { return desktop }
        let path = set.hasPrefix("~") ? home + set.dropFirst() : set
        return isFolder(path) ? path : desktop
    }

    /// Whether a picture can be looked for in `folder`: not when it goes to the clipboard, Messages or Preview.
    var toFile: Bool { target().map { $0 == "file" } ?? true }

    /// The files in `folder` now that were not in `before`; macOS writes a dot-file first, which is not the picture.
    func arrived(since before: Set<String>) -> [String] { names(folder).filter { !$0.hasPrefix(".") && !before.contains($0) }.sorted() }
}

/// What a system key touches outside the executor, so tests swap it out.
struct MediaEnv {
    var volume: () -> VolumeReading = { VolumeReading.live() }
    var screenshots = ScreenshotSpot()
    var sleep: (Double) -> Void = { usleep(UInt32($0 * 1_000_000)) }
    /// A change is looked for every `poll` seconds, for at most `settle` (a screenshot: `shotSettle`).
    var poll = 0.05
    var settle = 0.6
    var shotSettle = 2.0
}
