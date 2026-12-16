from freefall.config import Config
from freefall.server.session import Session
from freefall.types import DisplayGeometry, Frame


def test_a_session_brain_turn_carries_the_cursor():
    s = Session(Config(provider="fake", decider="fake"))
    frame = Frame(b"", 1280, 800, 0.0, display=DisplayGeometry(1, 0.0, 0.0, 1440.0, 900.0, 2.0))
    assert s.brain()._cursor_px(frame) is None  # typed text carries no pointer
    s.request_pointer = {"x": 720.0, "y": 450.0}
    assert s.brain()._cursor_px(frame) == (640, 400)
