"""Files by voice: the phrases, and the one rule that decides which paths `open` may start."""

import re
from pathlib import Path

from freefall.commands import parse_line
from freefall.reflex import find
from freefall.safety.documents import DOCUMENT_TYPES
from freefall.safety.offline import offline_verdict


def _verdict(line: str) -> str:
    return offline_verdict(parse_line(line), app=None, table=None, after=None).action


def test_file_phrases_become_open_lines_and_nothing_else_does():
    said = {
        "open the newest download": 'open "newest download"',
        "Open my latest PDF!": 'open "newest pdf"',
        "pull up the most recent screenshot": 'open "newest screenshot"',
        "show it in Finder": 'open "reveal it"',
        "reveal the latest download in finder": 'open "reveal newest download"',
    }
    for text, line in said.items():
        assert find(text, size=(1440, 900)).lines == (line,), text
    for text in ("open the newest tab", "open safari", "show it", "delete the newest download", "open the newest download and run it"):
        got = find(text, size=(1440, 900))
        assert got is None or "newest" not in "".join(got.lines), text


def test_new_kinds_and_spanish():
    said = {
        "open the latest document": 'open "newest document"',
        "open the newest file": 'open "newest download"',
        "open my last picture": 'open "newest photo"',
        "open the most recent image": 'open "newest photo"',
        "reveal the newest file in finder": 'open "reveal newest download"',
        "abre mi ultima descarga": 'open "newest download"',
        "abre mi ultimo pdf": 'open "newest pdf"',
        "Abre la última captura de pantalla": 'open "newest screenshot"',
        "abre el archivo mas reciente": 'open "newest download"',
        "abre el documento mas reciente": 'open "newest document"',
        "muestra la ultima foto en finder": 'open "reveal newest photo"',
    }
    for text, line in said.items():
        assert find(text, size=(1440, 900)).lines == (line,), text


def test_last_file_stays_with_claude():
    for text in ("open the last file", "open my last document", "abre el ultimo archivo", "open the newest file and email it", "what is the newest file", "abre el archivo nuevo"):
        got = find(text, size=(1440, 900))
        assert got is None or "newest" not in "".join(got.lines), text


def test_open_asks_for_any_path_that_is_not_a_plain_document():
    for path in ("~/Downloads/a.pdf", "~/Pictures/a.PNG", "~/Projects", "~/Downloads/", "reveal newest pdf", "newest download"):
        assert _verdict(f'open "{path}"') == "allow", path
    for path in ("~/x.py", "/Users/me/Downloads/setup.dmg", "~/a.webloc", "~/a.docm", "~/Downloads/a.pdf.js", "~/a.svg", "~/a.html"):
        assert _verdict(f'open "{path}"') == "confirm", path


def test_the_swift_and_python_allowlists_are_the_same():
    swift = Path(__file__).parents[1] / "app/Sources/FreefallCore/OpenTarget.swift"
    block = re.search(r"documentTypes: Set<String> = \[(.*?)\]", swift.read_text(), re.DOTALL)[1]
    assert set(re.findall(r'"(\w+)"', block)) == DOCUMENT_TYPES
