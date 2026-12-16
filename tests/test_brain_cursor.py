from freefall.config import Config
from freefall.server.session import Session
from freefall.types import Frame


def test_a_session_brain_turn_carries_the_pointer_of_the_frame_the_client_sends():
    s = Session(Config(provider="fake", decider="fake"))
    s.displays = {1: {"id": 1, "origin": [0.0, 0.0], "width_pt": 1440.0, "height_pt": 900.0}}
    frame = Frame(b"", 1280, 800, 0.0, meta={"display": 1})  # the wire's frames carry no display geometry
    assert s.brain()._cursor_px(frame) is None  # typed text carries no pointer
    s.request_pointer = {"x": 720.0, "y": 450.0}
    assert s.brain()._cursor_px(frame) == (640, 400)
