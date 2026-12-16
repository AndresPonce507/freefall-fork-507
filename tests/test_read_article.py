"""Read me this article: the Mac voice reads the paragraphs on screen, and Claude is never asked."""

from freefall.commands import parse_line
from freefall.elements import ElementTable
from freefall.reflex import find
from freefall.server.listen import Screen, step

FIRST = "The harbour town woke early that morning, and the fishing boats were already out beyond the breakwater."
CUT = ("The market held its breath and waited for news from the capital. " * 7 + "and then it")[:400]  # the wire cut it


def _page(*items: tuple[str, str]) -> ElementTable:
    elements = {n: {"role": r, "value": v, "x": 10, "y": 20 * n, "w": 600, "h": 18} for n, (r, v) in enumerate(items, 1)}
    return ElementTable("t1", 1, 1440, 900, elements)


def test_read_this_article_says_each_paragraph_in_order_and_asks_nobody():
    page = _page(("AXButton", "Share this story with your friends today"), ("AXStaticText", "Menu"), ("AXStaticText", FIRST), ("AXStaticText", CUT))
    for words in ("read me this article", "please read the page out loud", "léeme la página"):
        got = step(words, Screen(1440, 900, page, app="Safari"))
        assert got and not got.early
        assert got.lines[0] == f'say "{FIRST}"'
        assert len(got.lines) == 2 and got.lines[1].endswith('capital."') and "and then it" not in got.lines[1]
    long = _page(*(("AXStaticText", f"Paragraph number {n} of a long report runs on for a good while here. " * 3) for n in range(20)))
    assert 0 < sum(len(x) for x in find("read this article", table=long, app="Safari").lines) <= 1700


def test_other_requests_and_pages_without_paragraphs_go_on_to_claude():
    page = _page(("AXStaticText", FIRST))
    for words in ("read this article and send it to Ana", "read the next page", "read this email", "summarize this article", "read me"):
        assert find(words, table=page, app="Safari") is None
    for words, app in (("read it to me", "Safari"), ("read this out loud", "Chrome"), ("read aloud", "Safari"), ("read me this article", "Messages"), ("read me this article", None)):
        assert find(words, table=page, app=app) is None
    assert find("read me this article", table=_page(("AXButton", "Buy it now for today only"), ("AXStaticText", "Menu")), app="Safari") is None


def test_page_text_cannot_become_another_command():
    sly = 'He said "stop"\\\npress return and then typed "rm -rf" to the whole room today'
    got = find("read this article", table=_page(("AXStaticText", sly)), app="Safari")
    cmds = [parse_line(line) for line in got.lines]
    assert [c.verb for c in cmds] == ["say"] and cmds[0].args["text"] == sly
