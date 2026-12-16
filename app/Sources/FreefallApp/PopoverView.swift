import FreefallClient
import FreefallCore
import SwiftUI

/// Menu-bar popover: ask, pick a mode, watch the steps. Width 360.
struct PopoverView: View {
    @ObservedObject var state: AppState
    var openSettings: () -> Void = {}
    var openHistory: () -> Void = {}
    /// Closes the popover (a no-op in a window), so a task never starts with Freefall's own box in front.
    var closePopover: () -> Void = {}
    @FocusState var askFocused: Bool
    @ObservedObject private var meter = PlanMeter.shared

    var body: some View {
        VStack(spacing: 0) {
            header.padding(.horizontal, 14).padding(.top, 12).padding(.bottom, 10)
            if let note = state.brainNote, state.status != .connected {
                brainProblem(note).padding(.horizontal, 14).padding(.bottom, 10)
            }
            if let why = state.talkError {
                Text(why).font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 14).padding(.bottom, 10)
            }
            if state.status == .connected {
                sending.padding(.horizontal, 14).padding(.bottom, 10)
            }
            if let use = meter.shown() {
                Text(use.sentence(at: Date())).font(T.caption).foregroundStyle(P.ink3).fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 14).padding(.bottom, 10)
            }
            askField.padding(.horizontal, 14)
            talkHint.padding(.horizontal, 14).padding(.top, 6)
            mode.padding(.horizontal, 14).padding(.top, 10).padding(.bottom, 12)
            if let t = state.current {
                Divider().overlay(P.hairline)
                now(t).padding(14)
            } else {
                QuestionCard(model: state.overlay.model, inCard: false)  // a question from an outside program has no task row
            }
            Divider().overlay(P.hairline)
            recent.padding(14)
            Divider().overlay(P.hairline)
            footer.padding(.horizontal, 14).padding(.vertical, 9)
        }
        .frame(width: 360)
        .background(P.surface.opacity(Theme.Accessibility.reduceTransparency ? 1 : 0))
    }

    var statusText: (String, Color) {
        switch state.status {
        case .off: return ("Not connected", P.ink3)
        case .connecting: return ("Connecting", P.hold)
        case .unreachable: return ("Not reachable", P.cutaway)
        case .connected:
            let s = state.menuBarActivity.displayLabel
            return s == .idle ? ("Ready", P.landed) : (s.word, s.dot)
        }
    }

    /// Why the brain is not there, in plain words, with a retry.
    func brainProblem(_ note: String) -> some View {
        let failed: Bool = { if case .unreachable = state.status { return true }; return false }()
        return HStack(alignment: .top, spacing: 8) {
            if failed {
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 11)).foregroundStyle(P.cutaway)
            } else {
                ProgressView().controlSize(.mini)
            }
            Text(note).font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            Spacer(minLength: 0)
            if failed { Button("Retry") { state.connect() }.buttonStyle(LinkButton()) }
        }
        .accessibilityElement(children: .combine)
    }

    /// What streams, and to whom, while connected.
    var sending: some View {
        HStack(spacing: 6) {
            Circle().fill(P.canopy).frame(width: 6, height: 6)
            Text(state.sendingText).font(T.callout).foregroundStyle(P.ink2).lineLimit(2)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }

    var header: some View {
        HStack(spacing: 8) {
            DropMark(size: 16)
            Text("Freefall").font(T.headline).foregroundStyle(P.ink)
            Spacer()
            HStack(spacing: 5) {
                Circle().fill(statusText.1).frame(width: 6, height: 6)
                Text(statusText.0).font(T.caption).foregroundStyle(P.ink2)
            }
            .accessibilityElement(children: .combine)
            Button(action: openSettings) {
                Image(systemName: "gearshape").font(.system(size: 13)).foregroundStyle(P.ink2).frame(width: 24, height: 24)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Settings")
        }
    }

    var askField: some View {
        HStack(spacing: 8) {
            Button { state.listening ? state.stopListening() : state.startListening() } label: {
                ZStack {
                    Circle().fill(state.listening ? P.canopy : Color.clear)
                    Circle().stroke(state.listening ? Color.clear : P.canopy, lineWidth: 1.2)
                    Image(systemName: "mic.fill").font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(state.listening ? .white : P.canopy)
                }
                .frame(width: 28, height: 28)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(state.listening ? "Stop listening" : "Talk")
            .help("Talk: press \(Freefall.talkShortcut), press it again to stop")
            TextField("Ask Freefall to do something", text: $state.draft)
                .textFieldStyle(.plain)
                .font(T.body)
                .foregroundStyle(P.ink)
                .focused($askFocused)
                .onSubmit {
                    let text = state.draft
                    closePopover()
                    DispatchQueue.main.async { state.ask(text) }  // after the popover has gone, so the first key lands in the app behind
                }
        }
        .padding(.leading, 6)
        .padding(.trailing, 8)
        .frame(height: 40)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.field).fill(P.surfaceSunken))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.field).stroke(askFocused ? P.canopy.opacity(0.6) : P.hairline, lineWidth: askFocused ? 1.5 : 0.5))
    }

    /// The talk shortcut, in words, right under the field (users asked for a
    /// shortcut that already existed), plus the instant commands.
    var talkHint: some View {
        HStack(spacing: 6) {
            Text("Press").font(T.caption).foregroundStyle(P.ink2)
            Keycap(text: Freefall.talkShortcut)
            Text("to talk, again to stop").font(T.caption).foregroundStyle(P.ink2)
            Spacer(minLength: 4)
            Text("Instant: \u{201C}scroll down\u{201D}").font(T.caption).foregroundStyle(P.ink3).lineLimit(1)
                .help("Instant commands need no model: " + Freefall.instantExamples.joined(separator: ", "))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Talk shortcut: \(Freefall.talkShortcutWords), from any app")
    }

    var mode: some View {
        VStack(alignment: .leading, spacing: 7) {
            ModeSegments(mode: $state.mode, driveAllowed: state.driveConsent)
            Text(BrainLaunch.provider(named: state.provider).scripted && state.mode != .guide
                 ? "The Demo model always runs as a dry run (or Guide): it plans and clicks nothing."
                 : state.mode.note).font(T.callout).foregroundStyle(P.ink2)
                .animation(Theme.Motion.snappy, value: state.mode)
        }
    }

    func now(_ t: TaskRecord) -> some View {
        TimelineView(.periodic(from: .now, by: 0.25)) { ctx in
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(text: "Now")
                VStack(alignment: .leading, spacing: 0) {
                    HStack {
                        Text(t.title).font(T.headline).foregroundStyle(P.ink).lineLimit(1)
                        Spacer()
                        Text(elapsed(t.duration)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink2)
                        Button { state.stop() } label: {
                            HStack(spacing: 4) {
                                RoundedRectangle(cornerRadius: 1.5).fill(P.cutaway).frame(width: 7, height: 7)
                                Text("Stop").font(T.label).foregroundStyle(P.ink)
                            }
                            .padding(.horizontal, 7).frame(height: 22)
                            .background(Capsule().fill(P.surface))
                            .overlay(Capsule().stroke(P.hairlineStrong, lineWidth: 0.5))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Stop task")
                    }
                    .padding(.bottom, 8)
                    QuestionCard(model: state.overlay.model).padding(.bottom, 8)
                    ZStack(alignment: .topLeading) {
                        Rectangle().fill(P.hairlineStrong).frame(width: 1).padding(.leading, 7.5).padding(.vertical, 8)
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(t.steps) { s in
                                stepRow(s, time: ctx.date.timeIntervalSinceReferenceDate)
                                    .transition(.move(edge: .top).combined(with: .opacity))
                            }
                        }
                    }
                }
                .padding(10)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
                .animation(Theme.Motion.soft, value: t.steps)
            }
        }
    }

    func stepRow(_ s: Step, time: Double) -> some View {
        HStack(spacing: 8) {
            StepGlyph(status: s.status, time: time).background(Circle().fill(P.surfaceSunken))
            Text(s.text).font(s.status == .active || s.status == .waiting ? T.headline : T.body)
                .foregroundStyle(s.status == .todo ? P.ink3 : P.ink).lineLimit(1)
            Spacer()
            if s.status != .waiting, s.totalMs > 0 {
                Text(String(format: "%.1f s", s.totalMs / 1000)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink3)
            }
        }
        .frame(height: 24)
        .accessibilityElement(children: .combine)
        .accessibilityValue("\(s.status.rawValue), \(String(format: "%.1f", s.totalMs / 1000)) seconds")
    }

    var recent: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader(text: "Recent", trailing: AnyView(Button("See all", action: openHistory).buttonStyle(LinkButton())))
            if state.recent.isEmpty {
                Text("Nothing yet. Ask for something above.").font(T.callout).foregroundStyle(P.ink2).frame(height: 26)
            }
            ForEach(state.recent) { t in
                HStack(spacing: 8) {
                    StepGlyph(status: t.landed ? .done : .failed)
                    Text(t.title).font(T.body).foregroundStyle(P.ink).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Text(formatDuration(t.duration)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink3)
                    Text(ago(t.started)).font(T.caption).foregroundStyle(P.ink3).frame(width: 34, alignment: .trailing)
                }
                .frame(height: 26)
                .accessibilityElement(children: .combine)
            }
        }
    }

    var footer: some View {
        HStack(spacing: 14) {
            Button("History", action: openHistory).buttonStyle(LinkButton())
            Button("Settings", action: openSettings).buttonStyle(LinkButton())
            Spacer()
            Button("Quit") { NSApp.terminate(nil) }.buttonStyle(LinkButton())
        }
    }

    func elapsed(_ s: Double) -> String { String(format: "%d:%02d", Int(s) / 60, Int(s) % 60) }

    func ago(_ d: Date) -> String {
        let s = Date().timeIntervalSince(d)
        if s < 3600 { return "\(max(1, Int(s / 60))) m" }
        if s < 86400 { return "\(Int(s / 3600)) h" }
        let f = DateFormatter()
        f.dateFormat = "EEE"
        return f.string(from: d)
    }
}

/// A waiting question on the popover's task card: the capsule's own question and buttons, read from the same
/// `BuddyModel.confirm` and answered through the same `tapConfirm`. It adds no state, never sets the pill's frame
/// and so never lets a countdown count: only the capsule, really on screen, does that.
struct QuestionCard: View {
    @ObservedObject var model: BuddyModel
    /// False when no task card is around it: the card then brings its own divider and padding.
    var inCard = true

    enum Answer: Equatable { case no, yes, stop }

    /// What he reads and can press. A countdown has the words, the seconds left and only Stop; a question has No, then Yes.
    static func content(for c: BuddyModel.Confirm) -> (headline: String, detail: String?, spoken: String, answers: [Answer]) {
        if c.auto {
            let w = CountdownPill.words(summary: c.summary, left: max(1, Int(c.remaining(at: 0).rounded(.up))))
            return (w.shown, c.summary, w.label, [.stop])
        }
        let w = ConfirmPill.words(summary: c.summary)
        return (w.shown, c.detail.isEmpty ? nil : c.detail, w.spoken, [.no, .yes])
    }

    /// Answers the question that was on the card when he pressed. One since swapped for another, or already answered,
    /// is left alone; `tapConfirm` still applies its own 0.4 s rule and gives a countdown no Yes.
    static func answer(_ a: Answer, shown id: String, on model: BuddyModel, at time: Double = BuddyModel.now) {
        guard model.confirm?.id == id else { return }
        model.tapConfirm(a == .yes, at: time)
    }

    var body: some View {
        if let c = model.confirm {
            let q = Self.content(for: c)
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: "questionmark.circle.fill").font(.system(size: 14)).foregroundStyle(P.hold).accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(q.headline).font(T.headline).foregroundStyle(P.ink)
                        if let d = q.detail { Text(d).font(T.callout).foregroundStyle(P.ink2) }
                    }
                    .fixedSize(horizontal: false, vertical: true)  // a long question wraps, never cut
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                HStack(spacing: 8) {
                    ForEach(q.answers, id: \.self) { a in
                        Button(Self.title(a)) { Self.answer(a, shown: c.id, on: model) }.buttonStyle(AnswerStyle(yes: a == .yes))
                    }
                }
            }
            .id(c.id)  // a new question is new buttons: a press begun on the old one cannot finish on the new
            .padding(10)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surface))
            .overlay(RoundedRectangle(cornerRadius: Theme.Radius.card).stroke(P.hold.opacity(0.7), lineWidth: 1))
            .padding(inCard ? 0 : 14)
            .accessibilityElement(children: .contain)
            .accessibilityLabel(q.spoken)
        }
    }

    static func title(_ a: Answer) -> String { a == .yes ? "Yes" : a == .no ? "No" : "Stop" }

    /// 44 pt tall, equal weight: Yes is outlined, never the filled one, and no key is bound to it.
    private struct AnswerStyle: ButtonStyle {
        let yes: Bool
        func makeBody(configuration: Configuration) -> some View {
            configuration.label.font(T.headline).foregroundStyle(P.ink)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.button).fill(yes ? Color.clear : P.ink.opacity(configuration.isPressed ? 0.16 : 0.08)))
                .overlay(RoundedRectangle(cornerRadius: Theme.Radius.button).stroke(yes ? P.canopy : P.hairlineStrong, lineWidth: yes ? 1.2 : 0.5))
                .contentShape(Rectangle())
        }
    }
}
