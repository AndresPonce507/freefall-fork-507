import ApplicationServices
import Testing
@testable import FreefallClient

@Suite struct MenuRunTests {
    private func leaf(_ title: String, enabled: Bool = true, _ log: Log) -> MenuEntry {
        MenuEntry(title: title, enabled: enabled, submenu: { nil }, press: { log.pressed.append(title); return log.answer })
    }

    private func menu(_ title: String, _ items: [MenuEntry]) -> MenuEntry {
        MenuEntry(title: title, enabled: true, submenu: { items }, press: { .failure })
    }

    private final class Log { var pressed: [String] = []; var answer = AXError.success }

    @Test func pathResolvesToItemAndNeverPressesMissingDisabledOrAMenu() {
        let log = Log()
        let bar = [menu("File", [leaf("Export as PDF…", log), leaf("Print…", enabled: false, log)])]
        #expect(MenuRun.run("file > export as pdf", in: bar) == .pressed(["File", "Export as PDF…"]))
        #expect(MenuRun.run("File > Export as PDF...", in: bar) == .pressed(["File", "Export as PDF…"]))
        #expect(log.pressed == ["Export as PDF…", "Export as PDF…"])
        #expect(MenuRun.run("File > Print", in: bar) == .disabled(["File", "Print…"]))
        #expect(MenuRun.run("File > Nope", in: bar) == .notFound)
        #expect(MenuRun.run("File", in: bar) == .notFound)  // a menu is never opened by hand
        #expect(MenuRun.run("File > ", in: bar) == .notFound)
        #expect(MenuRun.run("Apple > About This Mac", in: [menu("Apple", [leaf("About This Mac", log)])]) == .notFound)
        #expect(log.pressed.count == 2)
    }

    @Test func anItemPastTheSnapshotCapIsFoundByItsPath() {
        let log = Log()
        let marks = (1...600).map { leaf("Page \($0)", log) }
        let bar = [menu("Bookmarks", marks), menu("Window", [menu("Move & Resize", [leaf("Left & Right", log)])])]
        #expect(MenuRun.run("window > move & resize > left & right", in: bar) == .pressed(["Window", "Move & Resize", "Left & Right"]))
        log.answer = .cannotComplete  // a late reply (a sheet opened) means the press landed
        #expect(MenuRun.run("Window > Move & Resize > Left & Right", in: bar) == .pressed(["Window", "Move & Resize", "Left & Right"]))
        log.answer = .failure
        #expect(MenuRun.run("Window > Move & Resize > Left & Right", in: bar) == .failed(["Window", "Move & Resize", "Left & Right"]))
    }
}
