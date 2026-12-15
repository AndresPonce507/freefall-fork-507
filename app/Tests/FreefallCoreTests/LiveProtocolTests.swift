import Foundation
import Testing
@testable import FreefallCore

@Suite struct LiveProtocolTests {
    func envelope(_ json: String) throws -> Envelope { try Envelope.decode(json) }

    @Test func axQueryDecodesFromTheBrain() throws {
        let q = try envelope(#"{"type":"ax.query","id":"e4","ts":1,"data":{"query_id":"ax_1"}}"#)
        #expect(try q.payload(AXQuery.self).query_id == "ax_1")
    }

    @Test func axResultEncodesElementsInFramePixels() throws {
        let r = AXResult(queryID: "ax_1", app: "FixtureApp", elements: [
            AXElementInfo(role: "AXTextField", placeholder: "Search", id: "search-field", x: 907, y: 558, w: 259, h: 20),
        ], windows: [[900, 500, 420, 340]], frame: [1280, 831])
        let v = try JSONValue.from(r)
        let env = Envelope(type: EventType.axResult, ts: 2, data: v)
        let back = try Envelope.decode(try env.encoded()).payload(AXResult.self)
        #expect(back == r)
        #expect(try env.encoded().contains("\"placeholder\":\"Search\""))
        #expect(back.windows == [[900, 500, 420, 340]])
        #expect(try !env.encoded().contains("\"title\""))  // nil fields are omitted
    }

    @Test func sessionCreateAdvertisesItsCapabilities() throws {
        let c = SessionCreate(displays: [], mode: .background, inputBackend: "pid-events")
        #expect(c.capabilities == ["ax.query", "ax.elements", "voice.out"])
    }

    @Test func voiceFramesRoundTrip() throws {
        let pcm = Data([1, 0, 255, 127])
        let m = MediaFrame(kind: .voice, ts: 3.5, seq: 7, payload: pcm)
        let back = try MediaFrame.decode(m.encoded())
        #expect(back.kind == .voice && back.payload == pcm && back.seq == 7)
        #expect(m.encoded().first == 0x03)
    }
}
