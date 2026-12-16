"""Stop words and noise, said into the real ears while a task runs. Claude is never called: `start` and the early ask are recorders."""
import asyncio
import re
import unicodedata
from pathlib import Path
from types import SimpleNamespace

from freefall.config import Config
from freefall.server import listen
from freefall.server.listen import Request
from freefall.server.session import Session

SWIFT = Path(__file__).parent.parent / "app/Sources"
STOPS = ["don't do that", "no lo hagas", "no sigas", "cancela eso", "para eso", "ya para", "alto", "detente", "basta", "ya basta", "déjalo", "no lo mandes", "stop doing that", "wait a second", "don't send it",
         "no lo envíes", "cancela", "espera", "párate", "forget it", "never mind", "not that", "enough", "that's enough", "stop it please", "hold it"]
HALF = ["alto", "basta", "ya basta", "detente", "cancela eso", "para eso"]  # half heard they stop; "hold it", "forget it", "not that", "enough" wait for the whole sentence
REQUESTS = ["don't send it yet, change the subject first", "cancel my subscription", "wait for the download to finish"]
NOISE = ["um", "uh", "hmm", "okay", "yeah", "thank you", "gracias", "hello", "testing", "eh", "este", "gracias Freefall", "perfect", "nice", "thank you very much"]


async def heard(text, *, final=True, running=True, waiting=False, asked=None):
    s, sent, answers, early = Session(Config()), [], [], []

    async def start(*a, **k):
        sent.append(a)

    s.start, s.resolve, s.ears._ask = start, lambda key, value: answers.append(value), lambda h, t: early.append(t) or 1 / 0
    s.job = asyncio.create_task(asyncio.Event().wait()) if running else None
    s.claude_ask = asked and Request(*asked)
    if waiting:
        s.status, s.asking = "Waiting for you", {"q"}
    await s.ears.hear("u", text, final)
    await asyncio.gather(*s.ears.finals, return_exceptions=True)
    await asyncio.sleep(0.02)
    ended = bool(s.job and s.job.done())
    s.job and s.job.cancel()
    return SimpleNamespace(ended=ended, answers=answers, sent=sent, status=s.status, early=early)


def test_every_way_of_saying_stop_stops():
    async def run():
        for said in (v for w in STOPS for v in (w, f"Freefall, {w}", f"{w} por favor", f"no, {w}")):
            r = await heard(said)
            assert r.ended and not r.sent and r.status == "Paused", said  # the task ends and Claude is never asked
            r = await heard(said, waiting=True)
            assert r.answers and not any(r.answers) and not r.sent, said  # a waiting question or countdown is answered No
            r = await heard(said, running=False)
            assert not r.sent and r.status == "Listening", said  # nothing runs: nothing happens
        assert all([(await heard(w, final=False)).ended for w in HALF]) and not (await heard("hold it", final=False)).ended
    asyncio.run(run())


def test_a_stop_word_inside_a_request_does_not_stop():
    async def run():
        for said in REQUESTS:
            r = await heard(said)
            assert listen.stop_words(said) not in listen.STOP and len(r.sent) == 1 and r.status != "Paused", said  # it goes on to Claude as a request
        for said in ("stop the music", "para la música"):  # the Mac pauses the music itself (quick.py): not a stop, and Claude is not asked
            r = await heard(said)
            assert listen.stop_words(said) not in listen.STOP and not r.sent and r.status != "Paused", said
    asyncio.run(run())


def test_noise_is_never_sent_to_claude():
    async def run():
        for said in NOISE:
            for final in (True, False):
                r = await heard(said, final=final)
                assert not (r.ended or r.sent or r.answers or r.early), said  # the running task goes on, nothing is asked, early or late
            r = await heard(said, waiting=True)
            assert True not in r.answers and not r.sent, said  # no spoken word approves a question
        s = Session(Config())
        r = await heard("okay", running=False, asked=("open the second one or the first", (), None, s.clock.now() - 6, s.clock.now() - 5, "asked"))
        assert len(r.sent) == 1  # a yes to Claude's own question is its answer, even 5 s later
    asyncio.run(run())


def test_the_app_and_the_engine_know_the_same_stop_words():
    fold = lambda w: "".join(c for c in unicodedata.normalize("NFD", w.replace("'", " ").lower()) if not unicodedata.combining(c))
    app = (SWIFT / "FreefallClient/UtteranceText.swift").read_text()
    assert {fold(w) for w in re.findall(r'"([^"]+)"', re.search(r"static let stops[^=\n]*=\s*\[(.*?)\]", app, re.DOTALL)[1])} == {fold(w) for w in listen.STOP}
    assert "UtteranceText.isStop" in (SWIFT / "FreefallApp/Talk.swift").read_text()  # one list in the app, not a second copy
