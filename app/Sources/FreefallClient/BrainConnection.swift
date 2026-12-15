import Foundation
import FreefallCore

/// One WebSocket to the brain (`/v1/session`). Text frames are JSON
/// envelopes, binary frames are ignored. Callbacks arrive on the main queue.
public final class BrainConnection: NSObject, URLSessionWebSocketDelegate {
    public let url: URL
    public var onEvent: ((Envelope) -> Void)?
    public var onOpen: (() -> Void)?
    public var onClose: ((String) -> Void)?
    var task: URLSessionWebSocketTask?
    lazy var session = URLSession(configuration: .ephemeral, delegate: self, delegateQueue: nil)
    public private(set) var isOpen = false
    public private(set) var sentFrames = 0
    public private(set) var sentEvents = 0
    /// The last failure was an answer that is not a brain's (not a WebSocket upgrade), not silence.
    var answeredWrongly = false
    private let gate = NSLock()
    private var admitted = true
    /// False from `connect()` until session.create has left: nothing else may go first.
    private var helloOut = true
    private var refused = false
    private var held: [() -> Void] = []

    public init(url: URL) { self.url = url }

    public func connect() {
        gate.withLock { helloOut = false }
        let t = session.webSocketTask(with: url)
        t.maximumMessageSize = 16 << 20
        task = t
        t.resume()
        receive()
    }

    public func close() {
        task?.cancel(with: .normalClosure, reason: nil)
        isOpen = false
    }

    /// From now until `admit()` only the `hello` (session.create) leaves; the
    /// rest waits here (the newest 256) and is dropped for good if the brain is refused.
    public func requireProof() { gate.withLock { admitted = false } }

    public func admit() {
        let waiting = gate.withLock { () -> [() -> Void] in
            admitted = true
            return takeHeldIfReady()
        }
        waiting.forEach { $0() }
    }

    /// Caller holds the lock. What waited goes out once the proof (if any) checked out and the hello left.
    private func takeHeldIfReady() -> [() -> Void] {
        guard admitted, helloOut else { return [] }
        defer { held = [] }
        return held
    }

    public func refuse() {
        gate.withLock {
            refused = true
            held = []
        }
        close()
    }

    private func deliver(hello: Bool = false, _ go: @escaping () -> Void) {
        let (now, waiting) = gate.withLock { () -> (Bool, [() -> Void]) in
            if refused { return (false, []) }
            if hello {
                helloOut = true
                return (true, takeHeldIfReady())
            }
            if admitted && helloOut { return (true, []) }
            if held.count >= 256 { held.removeFirst() }  // the newest matter most: the end of what he said
            held.append(go)
            return (false, [])
        }
        if now { go() }
        waiting.forEach { $0() }
    }

    public func send(_ env: Envelope, hello: Bool = false) {
        guard let text = try? env.encoded() else { return }
        deliver(hello: hello) { [weak self] in
            self?.sentEvents += 1
            self?.task?.send(.string(text)) { err in
                if let err { self?.closed("send failed: \(err.localizedDescription)") }
            }
        }
    }

    public func send(media: MediaFrame) {
        deliver { [weak self] in
            self?.sentFrames += 1
            self?.task?.send(.data(media.encoded())) { err in
                if let err { self?.closed("send failed: \(err.localizedDescription)") }
            }
        }
    }

    func receive() {
        task?.receive { [weak self] result in
            guard let self else { return }
            switch result {
            case .failure(let e):
                self.answeredWrongly = (e as? URLError)?.code == .badServerResponse
                self.closed(e.localizedDescription)
            case .success(let msg):
                if case .string(let s) = msg, let env = try? Envelope.decode(s) {
                    DispatchQueue.main.async { self.onEvent?(env) }
                }  // sound from the brain is never played
                self.receive()
            }
        }
    }

    func closed(_ why: String) {
        guard isOpen || task != nil else { return }
        isOpen = false
        task = nil
        DispatchQueue.main.async { self.onClose?(why) }
    }

    public func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask, didOpenWithProtocol protocol: String?) {
        isOpen = true
        DispatchQueue.main.async { self.onOpen?() }
    }

    public func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask,
                           didCloseWith closeCode: URLSessionWebSocketTask.CloseCode, reason: Data?)
    {
        let r = reason.map { String(decoding: $0, as: UTF8.self) } ?? ""
        closed("closed (\(closeCode.rawValue))\(r.isEmpty ? "" : ": " + r)")
    }
}

/// What he says while the engine is being restarted: kept for at most 10 seconds, oldest first, and
/// handed over only when the caller says the new engine has proved itself (the `connected` event).
public final class Outbox<Item> {
    public static var keepFor: TimeInterval { 10 }
    private let lock = NSLock()
    private let now: () -> Date
    private var items: [(at: Date, item: Item)] = []

    public init(now: @escaping () -> Date = Date.init) { self.now = now }

    public func hold(_ item: Item) {
        lock.withLock {
            prune()
            items.append((now(), item))
        }
    }

    /// Everything still fresh, in the order it was said. The box is empty afterwards.
    public func release(_ send: (Item) -> Void) {
        let out = lock.withLock { () -> [Item] in
            prune()
            defer { items = [] }
            return items.map(\.item)
        }
        out.forEach(send)
    }

    public func discard() { lock.withLock { items = [] } }

    private func prune() {
        let limit = now().addingTimeInterval(-Self.keepFor)
        items.removeAll { $0.at < limit }
    }
}
