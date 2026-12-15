import CoreMedia
import Foundation
import FreefallCore
import ScreenCaptureKit

extension ScreenCapturer {
    /// One picture of the display at its full size, for reading words: never in Private mode, never with Freefall's own
    /// windows in it, nil when the stream is down. Its mapping is the one of the frames, so its points are theirs.
    public func fullSizePicture() async -> ScreenWordsReader.Picture? {
        let (filter, area, edge) = queue.sync { (stream == nil ? nil : wordsFilter, display, options.maxEdge) }
        guard let filter, !stopped, area == fullDisplay else { return nil }
        let cfg = SCStreamConfiguration()
        cfg.width = Int((area.widthPt * area.scale).rounded())
        cfg.height = Int((area.heightPt * area.scale).rounded())
        cfg.pixelFormat = kCVPixelFormatType_32BGRA
        cfg.showsCursor = false
        guard let image = try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg) else { return nil }
        let (w, h) = Mapping.frameSize(widthPt: area.widthPt, heightPt: area.heightPt, scale: area.scale, maxEdge: edge)
        return .init(image: image, mapping: Mapping(shotW: w, shotH: h, display: area))
    }
}
