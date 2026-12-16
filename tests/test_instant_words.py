"""More phrases that run on the Mac alone: steering words, switch to, last tab, news sites, music and folders. No model, no real input."""
import pytest

from freefall import instant

LAST = (100.0, 0, 960)  # a scroll down, a second ago


def lines(text, app=None, last=LAST):
    found = instant.match(text, last_scroll=last, now=101.0, app=app)
    return found and instant.plan(found, 640, 400)


@pytest.fixture
def mac(monkeypatch, tmp_path):
    monkeypatch.setattr("freefall.apps.installed", lambda: ["Safari", "Notes", "Music", "Developer", "Freefall"])
    monkeypatch.setenv("HOME", str(tmp_path))
    for d in ("Developer", "Work/Projects"):
        (tmp_path / d).mkdir(parents=True)


def test_new_phrases_run_at_once(mac):
    table = {
        "too far": ["scroll 320 200 0 -480"], "that's too much": ["scroll 320 200 0 -480"],
        "the other way": ["scroll 320 200 0 -960"], "back": ["scroll 320 200 0 -960"], "no up": ["scroll 320 200 0 -960"],
        "up a little": ["scroll 320 200 0 -240"], "scroll back up a little": ["scroll 320 200 0 -240"],
        "slower": ["scroll 320 200 0 480"], "faster": ["scroll 320 200 0 1440"],
        "switch to Safari": ['open "Safari"'], "launch Notes": ['open "Notes"'],
        "go to bloomberg": ['open "https://www.bloomberg.com"'], "go to cnn": ['open "https://www.cnn.com"'],
        "open the new york times": ['open "https://www.nytimes.com"'], "open apple music": ['open "apple music"'],
    }
    for said, want in table.items():
        assert lines(said) == want, said
    assert lines("too far", last=None) is None  # nothing to steer
    assert lines("go back", "Safari") == ["press cmd+["]  # still the browser's Back
    assert lines("last tab", "Google Chrome", None) == ["press cmd+9"]
    assert lines("last tab", "Notes", None) is None  # cmd+9 means something else there


def test_scroll_more_goes_on_the_way_he_was_going(mac):
    assert lines("scroll more", last=(100.0, 0, -960)) == ["scroll 320 200 0 -960"]
    assert lines("scroll more", last=None) == ["scroll 320 200 0 960"]  # no scroll before it: down


def test_my_x_folder_opens_only_a_folder(mac):
    assert lines("open the developer folder", last=None) == ['open "~/Developer"']  # not Developer.app
    assert lines("open my projects folder", last=None) == ['open "~/Work/Projects"']
    assert lines("open the music folder", last=None) == ['open "~/Music"']
    assert lines("go to my freefall folder", last=None) is None  # no such folder: Claude's
    assert lines("open the Downloads folder", last=None) == ['open "Downloads"']
