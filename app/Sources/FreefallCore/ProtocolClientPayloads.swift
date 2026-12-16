import Foundation

// MARK: - Typed payloads (client -> brain)

public struct DisplayInfo: Codable, Equatable, Sendable {
    public var id: UInt32
    public var width_pt: Double
    public var height_pt: Double
    public var scale: Double
    public var origin: [Double]  // [x, y] in Quartz global points (top-left origin)

    public init(id: UInt32, widthPt: Double, heightPt: Double, scale: Double, originX: Double, originY: Double) {
        self.id = id
        self.width_pt = widthPt
        self.height_pt = heightPt
        self.scale = scale
        self.origin = [originX, originY]
    }
}

public enum InputMode: String, Codable, CaseIterable, Sendable {
    case dryRun = "dry-run"
    case background
    case drive
    /// Explain, point and draw; never act. The executor refuses every acting
    /// command in this mode (Command.isGuideSafe) and posts no OS event.
    case guide
}

public struct SessionCreate: Codable, Equatable, Sendable {
    public var client: String
    public var displays: [DisplayInfo]
    public var modes: [String]
    public var mode: String
    public var input_backend: String
    public var target_app: String?
    /// "screen" (whole display) or "app" (Private mode: only target_app's windows).
    public var capture: String?
    /// false: the user turned confirmations off; the brain never asks.
    public var confirmations: Bool?
    /// Optional features this client implements: "ax.query", "voice.out".
    public var capabilities: [String]?
    /// Fresh per session; the brain answers with `proof` in session.created.
    public var nonce: String?

    public init(client: String = Freefall.clientName, displays: [DisplayInfo], mode: InputMode, inputBackend: String, targetApp: String? = nil,
                capture: CaptureMode = .defaultMode, confirmations: Bool = true,
                capabilities: [String]? = Freefall.capabilities, nonce: String? = nil) {
        self.client = client
        self.displays = displays
        self.modes = mode == .dryRun ? ["dry-run"] : ["dry-run", mode.rawValue]
        self.mode = mode.rawValue
        self.input_backend = inputBackend
        self.target_app = targetApp
        self.capture = capture.rawValue
        self.confirmations = confirmations ? nil : false
        self.capabilities = capabilities
        self.nonce = nonce
    }
}

/// Words while he talks. `text` is the whole utterance so far; `final` ends it.
public struct InputSpeech: Codable, Equatable, Sendable {
    public var utterance: String
    public var text: String
    public var final: Bool
    public var pointer: ClientState.Point?
    /// What he selected or copied, when his final words asked for it (`Selection`).
    public var selected: String?
    public var clipboard: String?
    public var cut: [String]?
    public var withheld: [String]?
    public init(utterance: String, text: String, final: Bool, pointer: ClientState.Point? = nil,
                selected: String? = nil, clipboard: String? = nil, cut: [String]? = nil, withheld: [String]? = nil) {
        self.utterance = utterance
        self.text = text
        self.final = final
        self.pointer = pointer
        self.selected = selected
        self.clipboard = clipboard
        self.cut = cut
        self.withheld = withheld
    }
}

/// A typed request. `selected` and `clipboard` are there only when the words asked for them; `cut` lists
/// those cut at 4000 characters and `withheld` those not read because they may hold a password.
public struct InputTextAppend: Codable, Equatable, Sendable {
    public var text: String
    public var selected: String?
    public var clipboard: String?
    public var cut: [String]?
    public var withheld: [String]?
    public init(text: String, selected: String? = nil, clipboard: String? = nil, cut: [String]? = nil, withheld: [String]? = nil) {
        self.text = text
        self.selected = selected
        self.clipboard = clipboard
        self.cut = cut
        self.withheld = withheld
    }
}

/// One actionable element, frame in screenshot pixels of the latest frame.
public struct AXElementInfo: Codable, Equatable, Sendable {
    public var role: String
    public var title: String?
    public var label: String?
    public var placeholder: String?
    public var id: String?
    public var value: String?
    public var x: Int
    public var y: Int
    public var w: Int
    public var h: Int
    /// Element-table id (`ax.elements` only).
    public var n: Int?
    /// false when the element is disabled (`ax.elements` only; omitted when enabled).
    public var enabled: Bool?
    /// true for the element that holds keyboard focus; omitted otherwise.
    public var focused: Bool?
    /// true for a word the client read off the screen; omitted for what the app listed.
    public var read: Bool?
    public init(role: String, title: String? = nil, label: String? = nil, placeholder: String? = nil, id: String? = nil, value: String? = nil,
                x: Int, y: Int, w: Int, h: Int, n: Int? = nil, enabled: Bool? = nil, focused: Bool? = nil, read: Bool? = nil) {
        self.n = n
        self.enabled = enabled
        self.focused = focused
        self.read = read
        self.role = role
        self.title = title
        self.label = label
        self.placeholder = placeholder
        self.id = id
        self.value = value
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }
}

public struct AXResult: Codable, Equatable, Sendable {
    public var query_id: String
    public var app: String?
    public var elements: [AXElementInfo]
    /// The app's window rectangles [x, y, w, h] in frame pixels.
    public var windows: [[Int]]?
    /// [width, height] of the frame these pixel coordinates belong to.
    public var frame: [Int]?
    public init(queryID: String, app: String?, elements: [AXElementInfo], windows: [[Int]]? = nil, frame: [Int]? = nil) {
        query_id = queryID
        self.app = app
        self.elements = elements
        self.windows = windows
        self.frame = frame
    }
}

/// `ax.elements`: the target app's numbered element table, pushed after the
/// frame it was read for. `unchanged: true` (no `elements`) says table
/// `table` still holds for frame `frame_seq`.
public struct AXElements: Codable, Equatable, Sendable {
    public var table: String
    public var frame_seq: UInt32
    public var frame: [Int]  // [w, h] of the frame the rects are in
    public var elements: [AXElementInfo]?
    public var truncated: Bool?
    public var unchanged: Bool?
    /// The front app's name and bundle id, when a whole-screen client sent the table for it.
    public var app: String?
    public var bundle: String?
    /// The title of the front window, at most `titleLimit` characters, so the engine knows which page he is on.
    public var title: String?
    public static let titleLimit = 200
    /// With an empty list: what the walk found, as counts only, so an app that stays empty can be told from one that never loaded.
    public var nothing_listed: NothingListed?
    public init(table: String, frameSeq: UInt32, frame: [Int], elements: [AXElementInfo]?, truncated: Bool? = nil, unchanged: Bool? = nil,
                app: String? = nil, bundle: String? = nil, title: String? = nil, nothingListed: NothingListed? = nil) {
        self.table = table
        frame_seq = frameSeq
        self.frame = frame
        self.elements = elements
        self.truncated = truncated
        self.unchanged = unchanged
        self.app = app
        self.bundle = bundle
        let t = title?.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.prefix(Self.titleLimit)
        self.title = t.flatMap { $0.isEmpty ? nil : String(String.UnicodeScalarView($0)) }
        nothing_listed = nothingListed
    }
}

/// What a walk of the app's windows found when it listed nothing: counts only, never a title or page text.
public struct NothingListed: Codable, Equatable, Sendable {
    public var windows: Int
    public var roots: Int
    public var read: Int
    public var off_display: Int
    public var covered: Int
    public var unnamed: Int
    public var seconds: Double
    public init(windows: Int, roots: Int, read: Int, offDisplay: Int, covered: Int, unnamed: Int, seconds: Double) {
        self.windows = windows
        self.roots = roots
        self.read = read
        off_display = offDisplay
        self.covered = covered
        self.unnamed = unnamed
        self.seconds = seconds
    }
}

/// One menu-bar item of the front app (`ax.menu`).
public struct AXMenuItem: Codable, Equatable, Sendable {
    public var path: [String]
    /// Freefall's combo grammar ("cmd+n"); nil when the item has no shortcut.
    public var keys: String?
    public var enabled: Bool
    public init(path: [String], keys: String? = nil, enabled: Bool) {
        self.path = path
        self.keys = keys
        self.enabled = enabled
    }
}

/// `ax.menu`: the front app's menu bar, read without opening a menu. At most 400 items.
public struct AXMenu: Codable, Equatable, Sendable {
    public var app: String
    public var bundle: String?
    public var items: [AXMenuItem]
    public init(app: String, bundle: String? = nil, items: [AXMenuItem]) {
        self.app = app
        self.bundle = bundle
        self.items = items
    }
}

public struct CommandResult: Codable, Equatable, Sendable {
    public var cmd_id: String
    public var ok: Bool
    public var at: Double
    public var error: String?
    public var observed: JSONValue?

    public init(cmdID: String, ok: Bool, at: Double, error: String? = nil, observed: JSONValue? = nil) {
        self.cmd_id = cmdID
        self.ok = ok
        self.at = at
        self.error = error
        self.observed = observed
    }
}

public struct CommandResults: Codable, Equatable, Sendable {
    public var results: [CommandResult]
    public init(results: [CommandResult]) { self.results = results }
}

public enum NackScope: String, Codable, Sendable {
    case userInput = "user-input"  // he took over: a click, a key, a scroll, a drag, or movement that goes on
    case bump  // mouse movement alone, a second at most
    case escape
    case permission
}

public struct InputNack: Codable, Equatable, Sendable {
    public var scope: NackScope
    public var cmd_ids: [String]
    public var released: [String]
    public init(scope: NackScope, cmdIDs: [String], released: [String]) {
        self.scope = scope
        self.cmd_ids = cmdIDs
        self.released = released
    }
}

public struct ConfirmReply: Codable, Equatable, Sendable {
    public var confirm_id: String
    public var approved: Bool
    /// Why a no is not his: `not_shown`, the countdown could not be shown to him. Absent from an older app.
    public var reason: String?
    public init(confirmID: String, approved: Bool, reason: String? = nil) {
        self.confirm_id = confirmID
        self.approved = approved
        self.reason = reason
    }
}

public struct ClientState: Codable, Equatable, Sendable {
    public struct Point: Codable, Equatable, Sendable {
        public var x: Double
        public var y: Double
        public init(x: Double, y: Double) { self.x = x; self.y = y }
    }
    public struct Focus: Codable, Equatable, Sendable { public var role: String; public var title: String }
    public var held: [String]
    public var frontmost_app: String?
    public var pointer: Point
    public var ax_focus: Focus?
    /// The displays again, sent when the display he works on changes (same shape as in `session.create`).
    public var displays: [DisplayInfo]?
    public init(held: [String], frontmostApp: String?, pointerX: Double, pointerY: Double, axFocus: (role: String, title: String)? = nil) {
        self.held = held
        self.frontmost_app = frontmostApp
        self.pointer = Point(x: pointerX, y: pointerY)
        self.ax_focus = axFocus.map { Focus(role: $0.role, title: $0.title) }
    }
}

public struct FrameMeta: Codable, Equatable, Sendable {
    public var seq: UInt32
    public var width: Int
    public var height: Int
    public var display: UInt32
    public var scale: Double
    public var changed_rect: [Int]?  // [x, y, w, h] in frame pixels; [] = unchanged (heartbeat)
    public var changed_rects: [[Int]]?  // up to 4 [x, y, w, h] boxes inside changed_rect
    /// Screen area the frame shows, `[x, y, w, h]` in global points, when it is
    /// a crop (the target app's windows) rather than the whole display.
    public var region: [Double]?
    /// Target-app capture: the number of the app's windows in the frame. A
    /// change (a dialog or sheet opened) always matters, however small.
    public var windows: Int?
    public init(seq: UInt32, width: Int, height: Int, display: UInt32, scale: Double, changedRect: [Int]?, changedRects: [[Int]]? = nil, region: [Double]? = nil,
                windows: Int? = nil) {
        self.seq = seq
        self.width = width
        self.height = height
        self.display = display
        self.scale = scale
        self.changed_rect = changedRect
        self.changed_rects = changedRects
        self.region = region
        self.windows = windows
    }
}
