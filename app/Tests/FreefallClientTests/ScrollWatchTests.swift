import Testing
@testable import FreefallClient

@Suite struct ScrollWatchTests {
    @Test func testFirstLookAfter30ms() {
        for (bar, sleeps, ms) in [(0.6, [0.03], 30), (0.5, [0.03] + Array(repeating: 0.1, count: 12), 1230)] {
            let e = Executor(mode: .background, targetApp: "FixtureApp", poster: RecordingPoster())
            var slept: [Double] = []
            e.scroll.sleep = { slept.append($0) }
            let spot = ScrollSpot(frame: nil, look: { ScrollReading(bar: bar) }, atEnd: { _ in nil }, step: { _, _ in false })
            let (j, took) = e.watch(spot, before: ScrollReading(bar: 0.5), down: true)
            #expect(slept == sleeps && took == ms, "bar \(bar): \(slept)")  // a page that moved is seen at 30 ms; one that did not is looked at every 100 ms to 1.2 s
            #expect((j.verdict == .moved) == (bar == 0.6))
        }
    }
}
