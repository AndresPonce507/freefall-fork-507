import Testing
@testable import FreefallCore

@Suite struct BrainProofTests {
    static let token = String(repeating: "ab", count: 32)
    /// The same literal as tests/test_brain_proof.py: both sides compute HMAC-SHA256(token text, nonce text).
    static let vector = "bddb631b136e7e9d17c37c2e1cebe3cad78caf64e7ec2919bc9db18f37e3e0f7"

    @Test func onlyTheProofForThisTokenAndNonceChecksOut() {
        #expect(BrainProof.proof(token: Self.token, nonce: "nonce-1") == Self.vector)
        #expect(BrainProof.verify(Self.vector, token: Self.token, nonce: "nonce-1"))
        for bad in [nil, "", "zz", String(Self.vector.dropLast()), Self.vector + "00", BrainProof.proof(token: Self.token, nonce: "nonce-2"), BrainProof.proof(token: "cd", nonce: "nonce-1")] {
            #expect(!BrainProof.verify(bad, token: Self.token, nonce: "nonce-1"), "\(bad ?? "nil")")
        }
        #expect(BrainProof.makeToken().count == 64 && BrainProof.makeToken() != BrainProof.makeToken())
        #expect(BrainProof.makeNonce() != BrainProof.makeNonce())
    }
}
