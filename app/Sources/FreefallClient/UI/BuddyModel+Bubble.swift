import Foundation

extension BuddyModel {
    public struct Bubble: Equatable {
        public enum Style: Equatable { case transcript, say, notice }
        public var text: String
        public var style: Style
        public var start: Double
        /// Seconds the line stays up before it fades: his words and Freefall's both go after a moment.
        private var hold: Double {
            if style == .notice { return 1.2 }
            return (style == .say ? min(0.9, 0.022 * Double(text.count)) : 0) + 3 + 0.04 * Double(text.split(separator: " ").count)
        }
        /// When it begins to fade.
        public var fadeStart: Double { start + hold }
        public func expired(at time: Double) -> Bool { time > start + hold + Theme.Duration.slow }
        public func opacity(at time: Double) -> Double { max(0, min(1, 1 - (time - start - hold) / Theme.Duration.slow)) }
    }
}
