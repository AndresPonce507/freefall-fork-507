"""The whole-task grammar: every line the prompt shows parses, named lines keep their words."""
from freefall.brain.names import Named
from freefall.brain.prompt import build_context, system_prompt
from freefall.commands import Command, LineParser, parse_line
from freefall.types import Frame

PROMPT = system_prompt(named=True)


def shown_lines():
    """The left column (27 characters) of the prompt's Commands block, one entry per form."""
    block = PROMPT.split("Commands:\n")[1].split("\n\n")[0]
    for row in block.splitlines():
        for form in row[:27].strip().split(" | "):
            yield form.replace("W H", "800 600")


def named(line):
    p = parse_line(line)
    assert isinstance(p, Command) and p.verb == "named", p
    return p.args["named"]


def test_every_example_line_the_prompt_shows_parses():
    forms = list(shown_lines())
    assert len(forms) >= 10
    for form in forms:
        assert isinstance(parse_line(form, width=1280, height=800), Command), form
    assert PROMPT.startswith("You are Freefall. You operate a Mac")
    assert "write only ... on a line" in PROMPT
    assert system_prompt() != PROMPT  # a turn with a picture keeps today's prompt
    frame = Frame(b"", 1280, 800, 0)
    ctx = build_context(task="t", frame=frame, turn=1, max_turns=12, held="none", confirmed=[], feedback=[],
                        app="Mail")
    assert "Front app: Mail" in ctx


def test_named_lines_keep_the_name_and_the_text_exactly():
    assert named('press tab "Inbox"').role == "tab"
    assert named('press "Say \\"hi\\""').name == 'Say "hi"'
    n = named('type in "Message" "  It’s \\"fine\\"\\n / ñ "')
    assert (n.verb, n.name, n.text) == ("type", "Message", '  It’s "fine"\n / ñ ')
    # Not names: keys stay keys, and `type in` can still start ordinary text.
    assert parse_line("press tab").verb == "press"
    assert named('press button "Escape"') == Named("press", "Escape", role="button")
    assert named('press Button "Send"').role == "button" and named('press the "Send"').role is None
    assert parse_line('type "in the morning"').args == {"text": "in the morning"}
    assert parse_line("type in the morning").args == {"text": "in the morning"}


def test_scroll_down_needs_no_numbers():
    assert parse_line("scroll down", width=1000, height=600).raw == "scroll 500 300 0 400"
    grid = LineParser(width=1280, height=800, space="norm1000").feed("scroll down\n")[0]
    assert (grid.args["x"], grid.args["y"]) == (640, 400)


def test_a_line_of_only_dots_gives_nothing():
    assert parse_line("...") is None
    assert LineParser().feed("...\n") == []
