import AppKit
import Carbon
import Combine
import FreefallClient
import FreefallCore
import SwiftUI

// Freefall: menu-bar app. The Drop lives on screen; this shell is the quiet
// utility around it (popover, onboarding, settings, history).
//
//   Freefall.app                      normal launch
//   FreefallApp --shot popover|onboarding|settings|history [--theme light|dark] [--frame-file PATH]
//                                     render one window with sample data for screenshots
//                                     (no brain connection, no microphone, no prompts)

final class AppDelegate: NSObject, NSApplicationDelegate, NSPopoverDelegate {
    let state = AppState.shared
    var statusItem: NSStatusItem?
    let popover = NSPopover()
    var windows: [String: NSWindow] = [:]
    var hotkey: Hotkey?
    var talkKey = TalkKey()
    private var anchor: NSWindow?  // hangs the popover when the menu-bar button is hidden
    private var indicatorObserver: AnyCancellable?
    let pointer = Pointer(system: .live, file: FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Freefall/pointer-arrow.json"))
    private var meterObservers: [AnyCancellable] = []

    /// An accessory app shows no menu bar, but AppKit still finds the editing shortcuts
    /// (Cmd+V, Cmd+C, Cmd+A, Cmd+Z) through the main menu's key equivalents. Without one,
    /// nothing sends them to the focused field, so a key could not be pasted.
    func installMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Quit Freefall", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        main.addItem(appItem)
        let editItem = NSMenuItem()
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        main.addItem(editItem)
        NSApp.mainMenu = main
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        installMenu()
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.button?.image = StatusIcon.image(running: false)
        item.button?.target = self
        item.button?.action = #selector(togglePopover)
        item.button?.setAccessibilityLabel("Freefall")
        item.button?.toolTip = "Freefall: press \(Freefall.talkShortcut) to talk, press it again to stop"
        statusItem = item

        popover.behavior = .transient
        popover.delegate = self
        popover.contentViewController = NSHostingController(rootView: PopoverView(
            state: state, openSettings: { [weak self] in self?.show("settings") }, openHistory: { [weak self] in self?.show("history") },
            closePopover: { [weak self] in self?.popover.performClose(nil) }))

        pointer.off()  // a swap left by a crash
        state.overlay.model.companion = false
        let launchedHidden = StartVisible.run(NSApp)  // `open -j` starts us hidden, and nothing we order front shows until we are not
        state.overlay.show()
        indicatorObserver = state.$status.combineLatest(state.$captureMode, state.$privateApp)
            .combineLatest(state.$label, state.$listening, state.$pointerIcon)
            .sink { [weak self] _ in
                // Published emits before the properties are set.
                DispatchQueue.main.async { self?.refreshIndicator() }
            }
        meterObservers = [
            state.$provider.removeDuplicates().sink { [weak self] _ in  // also fires at launch
                DispatchQueue.main.async { PlanMeter.shared.providerChanged(); self?.refreshIndicator() }
            },
            PlanMeter.shared.objectWillChange.sink { [weak self] _ in DispatchQueue.main.async { self?.refreshIndicator() } },
            state.$label.removeDuplicates().scan((BuddyState.idle, BuddyState.idle)) { ($0.1, $1) }.sink {
                if PlanMeter.endsTask(from: $0.0, to: $0.1) { PlanMeter.shared.taskEnded() }
            },
        ]
        state.showDisclosure = { [weak self] in
            guard let self, self.windows["onboarding"]?.isVisible != true else { return }
            self.show("disclosure")
        }

        hotkey = Hotkey(keyCode: UInt32(kVK_ANSI_R), modifiers: UInt32(cmdKey),
                        down: { [weak self] in self?.talkKeyDown() },
                        up: { [weak self] in self?.talkKeyUp() })
        if !state.onboarded { show("onboarding") } else { state.connect() }
        state.talk.prepareMic()  // so the first word is not cut
        let atLogin = Self.launchedAtLogin()  // only the launch event knows
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in  // the button has no window yet
            self?.openPopover(hiddenStart: atLogin || launchedHidden)  // still no popover he did not ask for
        }
    }

    /// Opened again (Dock, Finder, Spotlight, `open`): show the popover, never hide it.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        openPopover(hiddenStart: false)
        return false
    }

    /// Hide Others from another app must not take the capsule away. No activation, so his app keeps the keys and ours do not come forward.
    func applicationDidHide(_ n: Notification) { StartVisible.run(NSApp) }

    static func launchedAtLogin() -> Bool {
        let event = NSAppleEventManager.shared().currentAppleEvent
        return event?.paramDescriptor(forKeyword: AEKeyword(keyAEPropData))?.enumCodeValue == AEKeyword(keyAELaunchedAsLogInItem)
    }

    func applicationWillTerminate(_ n: Notification) {
        pointer.off()
        state.session?.close()
        HistoryStore.save(state.tasks)
        PlanMeter.removeScratch()
        state.issues.flush()  // a failure just before quitting still lands
        state.brain.shutdown()  // only stops a brain this app started, and never starts one again
    }

    /// "42% Screen → Anthropic" next to the icon while frames stream (the Claude plan's use first, even when Freefall is off),
    /// with the full sentences as tooltip and accessibility label; the bare icon otherwise.
    func refreshIndicator() {
        guard let item = statusItem, let b = item.button else { return }
        let activity = state.menuBarActivity
        b.image = StatusIcon.image(running: activity.isActive)
        if state.pointerIcon && activity.isActive { pointer.on() } else { pointer.off() }
        let label = activity.displayLabel
        let word = label == .idle ? "" : ", \(label.word)"
        let meter = PlanMeter.shared.shown()
        let use = meter.map { " " + $0.sentence(at: Date()) } ?? ""
        if state.status == .connected {
            item.length = NSStatusItem.variableLength
            b.imagePosition = .imageLeading
            b.title = PlanUse.barTitle(meter, rest: state.menuBarTitle)
            b.toolTip = "\(state.sendingText). Press \(Freefall.talkShortcut) to talk, press it again to stop.\(use)"
            b.setAccessibilityLabel("Freefall\(word). \(state.sendingText)\(use)")
        } else {
            item.length = meter == nil ? NSStatusItem.squareLength : NSStatusItem.variableLength
            b.title = PlanUse.barTitle(meter, rest: nil)
            b.imagePosition = meter == nil ? .imageOnly : .imageLeading
            b.toolTip = "Freefall: press \(Freefall.talkShortcut) to talk, press it again to stop. Not sending anything.\(use)"
            b.setAccessibilityLabel("Freefall\(word)\(use)")
        }
    }

    /// ⌘R went down. TalkKey decides; this only carries out the answer.
    func talkKeyDown() {
        guard !OwnShortcut.isOwn() else { return }  // a ⌘R Freefall pressed for the app in front
        let now = ProcessInfo.processInfo.systemUptime
        let working = TalkKey.working(tasks: state.tasks, session: state.brainSession,
                                      connected: state.status == .connected, stopped: state.session?.stopped ?? false)
        switch talkKey.down(at: now, listening: state.listening, working: working, asking: state.overlay.model.confirm != nil) {
        case .startListening: state.startListening()
        case .stopListening: state.stopListening()
        case .stopEverything: state.stop()
        case .nothing: break
        }
    }

    /// ⌘R went up. Only a hold that started listening ends it here.
    func talkKeyUp() {
        guard !OwnShortcut.isOwn() else { return }
        if talkKey.up(at: ProcessInfo.processInfo.systemUptime) == .stopListening { state.stopListening() }
    }

    @objc func togglePopover() {
        if popover.isShown { popover.performClose(nil) } else { showPopover() }
    }

    /// Never activates the app or takes the key: a question waiting stays where it is.
    func openPopover(hiddenStart: Bool) {
        if PopoverOpening.decide(shown: popover.isShown, onboarded: state.onboarded, hidden: hiddenStart || NSApp.isHidden) == .show { showPopover() }
    }

    /// Under the menu-bar button; in full screen or behind the notch that button is not on screen, so from the top right of the screen with the pointer.
    func showPopover() {
        if let b = statusItem?.button, let w = b.window, w.occlusionState.contains(.visible),
           PopoverOpening.buttonUsable(w.frame, screens: NSScreen.screens.map(\.frame)) {
            popover.show(relativeTo: b.bounds, of: b, preferredEdge: .minY)
            return
        }
        let here = NSScreen.screens.first { $0.frame.contains(NSEvent.mouseLocation) } ?? NSScreen.main
        guard let here else { return }
        let a = NSWindow(contentRect: PopoverOpening.fallbackSpot(visible: here.visibleFrame), styleMask: .borderless, backing: .buffered, defer: false)
        a.backgroundColor = .clear
        a.hasShadow = false
        a.ignoresMouseEvents = true
        a.isReleasedWhenClosed = false
        a.level = .statusBar
        a.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        a.orderFrontRegardless()  // not the key window: it takes nothing from what he is typing in
        anchor = a
        if let v = a.contentView { popover.show(relativeTo: v.bounds, of: v, preferredEdge: .minY) }
    }

    func popoverDidClose(_ notification: Notification) {
        anchor?.orderOut(nil)
        anchor = nil
    }

    func show(_ name: String) {
        popover.performClose(nil)
        if let w = windows[name] {
            w.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        let w = AppWindows.make(name, state: state) { [weak self] in
            self?.windows[name]?.close()
            if name != "disclosure" { self?.state.connect() }  // accepting connects by itself
        }
        w.isReleasedWhenClosed = false
        w.center()
        windows[name] = w
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

enum AppWindows {
    static func make(_ name: String, state: AppState, onboardingDone: @escaping () -> Void = {}) -> NSWindow {
        let view: AnyView
        var style: NSWindow.StyleMask = [.titled, .closable, .miniaturizable]
        var title = "Freefall"
        switch name {
        case "onboarding":
            view = AnyView(OnboardingView(state: state, finish: onboardingDone))
            style.insert(.fullSizeContentView)
        case "settings":
            view = AnyView(SettingsView(state: state))
            title = "Settings"
            style.insert(.fullSizeContentView)
        case "history":
            view = AnyView(HistoryView(state: state))
            title = "History"
            style.insert(.fullSizeContentView)
        case "disclosure":
            view = AnyView(DisclosureView(state: state, done: onboardingDone))
            title = "What Freefall sends"
        default:
            view = AnyView(PopoverView(state: state).background(.regularMaterial))
        }
        let host = NSHostingController(rootView: view)
        let w = NSWindow(contentViewController: host)
        w.styleMask = style
        w.title = title
        if name == "onboarding" {
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
        }
        if name == "settings" || name == "history" {
            // Quiet chrome like the mock: no visible title, content runs under the bar.
            w.titleVisibility = .hidden
            w.titlebarAppearsTransparent = true
        }
        return w
    }
}

/// Menu-bar icon: template outline, with an orange dot during tasks or microphone capture.
enum StatusIcon {
    static func image(running: Bool) -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let img = NSImage(size: size, flipped: true) { _ in
            let k: CGFloat = 14 / 28
            let p = NSBezierPath()
            func pt(_ x: CGFloat, _ y: CGFloat) -> NSPoint { NSPoint(x: 2 + x * k, y: 2 + y * k) }
            p.move(to: pt(3, 3))
            p.line(to: pt(18.43, 7.34))
            p.appendArc(withCenter: pt(16, 16), radius: 9 * k, startAngle: atan2(7.34 - 16, 18.43 - 16) * 180 / .pi,
                        endAngle: atan2(18.43 - 16, 7.34 - 16) * 180 / .pi, clockwise: false)
            p.close()
            p.lineWidth = 1.4
            NSColor.black.setStroke()
            p.stroke()
            if running {
                NSColor(srgbRed: 1, green: 0.384, blue: 0.2, alpha: 1).setFill()
                NSBezierPath(ovalIn: NSRect(x: 13, y: 13, width: 4, height: 4)).fill()
            }
            return true
        }
        img.isTemplate = !running
        return img
    }
}

/// Global hotkey with press and release (push to talk), via Carbon.
final class Hotkey {
    var ref: EventHotKeyRef?
    var handler: EventHandlerRef?
    let down: () -> Void
    let up: () -> Void

    init(keyCode: UInt32, modifiers: UInt32, down: @escaping () -> Void, up: @escaping () -> Void) {
        self.down = down
        self.up = up
        var types = [EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
                     EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))]
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, event, data in
            guard let data, let event else { return noErr }
            let hk = Unmanaged<Hotkey>.fromOpaque(data).takeUnretainedValue()
            if GetEventKind(event) == UInt32(kEventHotKeyPressed) { hk.down() } else { hk.up() }
            return noErr
        }, 2, &types, me, &handler)
        RegisterEventHotKey(keyCode, modifiers, EventHotKeyID(signature: OSType(0x4646_4C4C), id: 1), GetApplicationEventTarget(), 0, &ref)
    }

    deinit {
        if let ref { UnregisterEventHotKey(ref) }
        if let handler { RemoveEventHandler(handler) }
    }
}

// MARK: - Entry

let argv = CommandLine.arguments
let app = NSApplication.shared
if let i = argv.firstIndex(of: "--shot"), i + 1 < argv.count {
    Shots.run(name: argv[i + 1], argv: argv)
} else {
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)
    withExtendedLifetime(delegate) { app.run() }
}
