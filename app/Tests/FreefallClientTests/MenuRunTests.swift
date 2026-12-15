import ApplicationServices
import Testing
@testable import FreefallClient

@Suite struct MenuRunTests {
    private let items = [
        MenuCommand(path: ["File", "Export as PDF…"], keys: nil, enabled: true),
        MenuCommand(path: ["File", "Print…"], keys: "cmd+p", enabled: false),
        MenuCommand(path: ["Apple", "About This Mac"], keys: nil, enabled: true),
    ]

    @Test func pathResolvesToItemAndNeverPressesMissingOrDisabled() {
        var pressed: [[String]] = []
        let press: ([String]) -> AXError = { pressed.append($0); return .success }
        #expect(MenuRun.run("file > export as pdf", items: items, press: press) == .pressed(["File", "Export as PDF…"]))
        #expect(pressed == [["File", "Export as PDF…"]])
        #expect(MenuRun.run("File > Export as PDF...", items: items, press: press) == .pressed(["File", "Export as PDF…"]))
        pressed = []
        #expect(MenuRun.run("File > Print", items: items, press: press) == .disabled(["File", "Print…"]))
        #expect(MenuRun.run("File > Nope", items: items, press: press) == .notFound)
        #expect(pressed.isEmpty)
    }

    @Test func appleMenuIsNeverATarget() {
        var pressed = false
        #expect(MenuRun.run("Apple > About This Mac", items: items) { _ in pressed = true; return .success } == .notFound)
        #expect(!pressed)
    }

    @Test func latePressCountsAsPressedNeverFailed() {
        #expect(MenuRun.run("File > Export as PDF", items: items) { _ in .cannotComplete } == .pressed(["File", "Export as PDF…"]))
        #expect(MenuRun.run("File > Export as PDF", items: items) { _ in .failure } == .failed(["File", "Export as PDF…"]))
    }
}
