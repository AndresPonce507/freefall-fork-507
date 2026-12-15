import Foundation
import Testing
@testable import FreefallCore

/// `open "https://…"` and `open "mailto:…"` go to the default handler; every other scheme is refused.
@Suite struct OpenWebTests {
    let home = "/Homes/me"

    func resolve(_ name: String) -> OpenTarget? {
        OpenTarget.resolve(name, home: home, isFolder: { _ in false }, list: { _ in [] })
    }

    @Test func opensWebAddressesAndMailLinks() {
        #expect(resolve("https://mail.google.com") == .web(url: "https://mail.google.com"))
        #expect(resolve("mailto:a@b.c") == .web(url: "mailto:a@b.c"))
    }

    @Test func mailLinksKeepOnlyTheirMailFields() {
        #expect(resolve("mailto:a@b.c?subject=Hi&attach=/etc/passwd&cc=d@e.f&attachment=/x") == .web(url: "mailto:a@b.c?subject=Hi&cc=d@e.f"))
        #expect(resolve("mailto:a@b.c?body=a%2Bb#x") == .web(url: "mailto:a@b.c?body=a%2Bb"))
        #expect(resolve("mailto:a@b.c%3Fattach=/etc/passwd") == nil && resolve("mailto:a@b.c%3fattach=/x") == nil)
    }

    @Test func refusesEveryOtherScheme() {
        for name in ["file:///etc/passwd", "javascript:alert(1)", "ftp://example.com", "myapp://open",
                     "tel:+507123456", "https:alert(1)", "mailto:"] {
            #expect(resolve(name) == nil, "\(name) must be refused")
        }
    }
}
