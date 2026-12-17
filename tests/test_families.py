"""The family hook: a family is asked only after the instant grammar finds nothing, and never when the sentence is refused."""

from freefall import families, reflex, refuse
from freefall.reflex import Reflex

SIZE = (1440, 900)


class Family:
    def __init__(self):
        self.answer, self.seen = Reflex(("press cmd+n",), "instant", False), []

    def find(self, said):
        self.seen.append(said.words)
        return self.answer


def test_a_family_answers_after_instant_fails(monkeypatch):
    family = Family()
    monkeypatch.setattr(families, "_modules", lambda: (family,))
    assert reflex.find("zork the thing", size=SIZE) is family.answer
    assert reflex.find("scroll down", size=SIZE).lines != family.answer.lines
    assert family.seen == ["zork the thing"]


def test_refuse_stops_every_family(monkeypatch):
    first, second = Family(), Family()
    monkeypatch.setattr(families, "_modules", lambda: (first, second))
    monkeypatch.setattr(refuse, "blocks", lambda text: True)
    assert reflex.find("zork the thing", size=SIZE) is None
    assert first.seen == second.seen == []
