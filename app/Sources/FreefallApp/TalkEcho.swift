import FreefallClient
import Foundation

/// While Freefall speaks the ear stays on, but of its text only his stop word (one not in Freefall's own line)
/// goes through, alone. When its voice ends the ear is replaced, so its echo is never glued to his next words
/// and his sound meanwhile waits for the new ear.
extension Talk {
    /// Its voice just started or ended. Started: his unfinished sentence is sent as it was, before the echo can join it.
    /// Ended: the ear's segment is its echo, so that ear is thrown away.
    func syncVoice() {
        let now = session()?.speaking == true
        defer { wasSpeaking = now }
        if now, !wasSpeaking { flushOpen() }
        if wasSpeaking, !now, !finishAsked { clearEar() }  // after the second press the finish ends it
    }

    /// The utterance not finished ends as it was last heard.
    func flushOpen() {
        if partial { deliver(partialText, true) }
    }

    func clearEar() {
        guard open, let old = ear else { return }
        flushOpen()
        old.stop()
        ear = nil
        retired = attempt
        armDeaf(generation)
        wantEar(generation)
    }

    /// What of `words`, heard while Freefall speaks, goes on: his stop phrase alone. Nil: none of it.
    func overVoice(_ words: String) -> String? {
        guard let s = session(), s.speaking, let stop = Speech.stopOver(words, voice: s.spokenLine) else { return nil }
        s.stopSpeaking()
        if !finishAsked { clearEar() }  // the echo before his stop goes too
        wasSpeaking = false
        return stop
    }
}
