extension ClientSession {
    /// A password app is in front: nothing of what is on screen, or said, is shown or sent.
    public var passwordAppInFront: Bool { front.passwordAppInFront() }
}
