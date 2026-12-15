import CryptoKit
import Foundation

/// The brain the app starts proves it holds the app's token, so a program
/// that merely listens on the port is never taken for the engine.
/// proof = hex(HMAC-SHA256(key: token text, message: nonce text)).
public enum BrainProof {
    public static let refusal = "Another program is using Freefall's connection. If you started it yourself, turn off Start brain automatically in Settings."
    public static let noAnswer = "Freefall's engine did not answer. Try again."
    public static let timeout: TimeInterval = 5

    public static func makeToken() -> String { randomHex(32) }
    public static func makeNonce() -> String { randomHex(16) }

    public static func proof(token: String, nonce: String) -> String {
        let mac = HMAC<SHA256>.authenticationCode(for: Data(nonce.utf8), using: SymmetricKey(data: Data(token.utf8)))
        return mac.map { String(format: "%02x", $0) }.joined()
    }

    /// Compared in constant time by CryptoKit; a malformed proof is just false.
    public static func verify(_ proof: String?, token: String, nonce: String) -> Bool {
        guard let proof, proof.count == 64, proof.allSatisfy(\.isHexDigit) else { return false }
        let mac = stride(from: 0, to: 64, by: 2).map { i -> UInt8 in
            let a = proof.index(proof.startIndex, offsetBy: i)
            return UInt8(proof[a...proof.index(after: a)], radix: 16) ?? 0
        }
        return HMAC<SHA256>.isValidAuthenticationCode(mac, authenticating: Data(nonce.utf8), using: SymmetricKey(data: Data(token.utf8)))
    }

    public static func proof(in data: [String: JSONValue]) -> String? {
        if case .string(let p)? = data["proof"] { return p }
        return nil
    }

    private static func randomHex(_ bytes: Int) -> String {
        var g = SystemRandomNumberGenerator()
        return (0..<bytes).map { _ in String(format: "%02x", UInt8.random(in: 0...255, using: &g)) }.joined()
    }
}

/// One connection's check. With no token (a brain he runs himself) it is open from the start.
public struct BrainHandshake {
    public enum State: Equatable, Sendable { case open, waiting, proven, refused }
    public let nonce: String?
    private let token: String?
    public private(set) var state: State

    public init(token: String?) {
        self.token = token
        nonce = token == nil ? nil : BrainProof.makeNonce()  // new for every connection
        state = token == nil ? .open : .waiting
    }

    public var allowsTraffic: Bool { state == .open || state == .proven }

    /// The one answer a waiting handshake takes; anything but the right proof refuses it for good.
    @discardableResult
    public mutating func accept(_ proof: String?) -> Bool {
        guard state == .waiting, let token, let nonce else { return allowsTraffic }
        state = BrainProof.verify(proof, token: token, nonce: nonce) ? .proven : .refused
        return allowsTraffic
    }

    public mutating func expire() { if state == .waiting { state = .refused } }
}
