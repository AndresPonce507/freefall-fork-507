import Foundation
import Testing
@testable import FreefallClient

@Suite struct EarLanguageTests {
    @Test func theEarUsesTheLanguageHeChose() {
        #expect(Ears.locale("es-MX").identifier(.bcp47) == "es-MX")
        #expect(Ears.locale("") == .current)
        #expect(Ears.locale(nil) == .current)
    }

    @Test func spanishUsesAnyInstalledSpanishNotOnlyMexican() {
        #expect(Ears.installedMatch("es-MX", in: ["en-US", "es-CL"]) == "es-CL")
        #expect(Ears.installedMatch("es-MX", in: ["es-CL", "es-MX"]) == "es-MX")
        #expect(Ears.installedMatch("es-MX", in: ["en-US"]) == nil)
    }

    @Test func aSentenceTheEarWasGuessingAtIsToldNotDropped() {
        guard #available(macOS 26.0, *) else { return }
        var given: [String] = [], told = 0
        AppleEar.settle("hola", [0.2, 0.3], give: { given.append($0) }, dropped: { told += 1 })
        #expect(given.isEmpty && told == 1)
        AppleEar.settle("hello", [0.9], give: { given.append($0) }, dropped: { told += 1 })
        #expect(given == ["hello"] && told == 1)
    }
}
