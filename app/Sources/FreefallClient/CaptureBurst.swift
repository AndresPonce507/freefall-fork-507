/// Decides which captured frames go to the brain. Pure: times are passed in.
///
/// Right after an action (a burst) changed frames flow every 40 ms and two
/// unchanged frames mark the settle points; otherwise it is the old rule:
/// changed frames at the stream rate, an unchanged one every `heartbeat`.
struct CaptureBurst {
    static let window = 0.7, burstGap = 0.04, marks = [0.25, 0.65]
    /// Least time between two examined frames outside a burst (0: the stream itself limits).
    var idleGap: Double
    var heartbeat: Double
    /// Off: nothing is examined or sent.
    var on = true
    private var start: Double?
    private var marksSent = 0
    private var lastExamined = -Double.infinity
    private var lastSent = -Double.infinity
    private(set) var firstOwed = false

    /// Switching on owes one frame at once.
    mutating func turnOn() {
        on = true
        firstOwed = true
    }

    mutating func begin(at now: Double) {
        start = now
        marksSent = 0
    }

    /// True when a frame with pixels at `now` is worth diffing at all.
    mutating func examine(now: Double) -> Bool {
        guard on, now - lastExamined >= (elapsed(now) == nil ? idleGap : Self.burstGap) else { return false }
        lastExamined = now
        return true
    }

    /// True when the frame should be sent. Changed frames are spaced by `examine`.
    mutating func send(now: Double, changed: Bool) -> Bool {
        guard on else { return false }
        let due: Bool
        if let t = elapsed(now) {
            let passed = Self.marks.filter { $0 <= t }.count
            due = changed || passed > marksSent
            marksSent = max(marksSent, passed)
        } else {
            due = changed || now - lastSent >= heartbeat
        }
        let go = due || firstOwed
        firstOwed = false
        if go { lastSent = now }
        return go
    }

    /// When a frame is owed without a new callback: a refused frame once the
    /// spacing gate opens, and the next unsent mark (never before the gate).
    func nextDue(now: Double, refused: Bool) -> Double? {
        guard on else { return nil }
        let open = lastExamined + (elapsed(now) == nil ? idleGap : Self.burstGap)
        var due = refused ? [open] : []
        if firstOwed { due.append(max(now, open)) }
        if let s = start, elapsed(now) != nil, marksSent < Self.marks.count { due.append(max(s + Self.marks[marksSent], open)) }
        return due.min()
    }

    private func elapsed(_ now: Double) -> Double? {
        guard let s = start, now - s < Self.window else { return nil }
        return now - s
    }
}
