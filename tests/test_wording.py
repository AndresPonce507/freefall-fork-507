"""What a planner turn carries for requests that write, compare or move things."""

from freefall.brain.opening import opening
from freefall.brain.prompt import system_prompt
from freefall.elements import parse_table
from freefall.types import Frame

W, H = 1280, 800
FRAME = Frame(jpeg=b"", width=W, height=H, t=0.0)
BUBBLE = "Maria: Perfecto. Oye, al final vamos el jueves o el viernes a las 10? Y trae la laptop, que la vamos a necesitar para la demo"


def screen():
    rows = [{"n": n, "role": "AXButton", "title": f"Chat {n}", "x": 4, "y": 70 * n, "w": 30, "h": 20} for n in range(1, 11)]
    return parse_table({"table": "t1", "frame_seq": 0, "frame": [W, H], "elements": [*rows, {"n": 11, "role": "AXStaticText", "value": BUBBLE, "x": 400, "y": 300, "w": 500, "h": 20}]})


def ask(words, app="WhatsApp"):
    messages, images = opening(words, FRAME, screen(), app=app)
    return messages[1].content, bool(images)


def test_a_reply_request_carries_the_whole_message_and_no_picture():
    for words in ("reply to Maria", "contéstale que sí", "dile que llego tarde"):
        context, picture = ask(words)
        assert BUBBLE[-40:] in context and not picture


def test_compare_and_picture_apps_send_the_picture_a_plain_click_does_not():
    assert all(ask(w)[1] for w in ("add the cheaper one to the cart", "compare these two", "top 3 results", "el más barato"))
    assert ask("open the third chat", app="Photos")[1] and ask("zoom in", app="Preview")[1]
    assert not ask("press Chat 3")[1]


def test_a_move_request_keeps_the_places_of_things():
    context, picture = ask("move it left of the window")
    assert picture and "#1 button" in context and "@" in context and "@" not in ask("press Chat 3")[0]


def test_both_prompts_carry_the_wording_block_the_note_and_the_media_keys():
    for prompt in (system_prompt(named=True), system_prompt(named=False)):
        assert "in the language of the chat or email he answers" in prompt and "No filler" in prompt
        assert "playpause" in prompt and 'note "' in prompt


def test_a_busy_screen_sends_the_picture_for_a_reply_so_the_box_keeps_its_place():
    long = [{"n": n, "role": "AXButton", "title": f"Chat {n}", "value": f"bubble {n} " + "words " * 80, "x": 4, "y": 18 * n, "w": 300, "h": 16} for n in range(1, 41)]
    box = {"n": 60, "role": "AXTextArea", "title": "Type a message", "x": 400, "y": 740, "w": 600, "h": 30}
    messages, images = opening("reply to Maria", FRAME, parse_table({"table": "t1", "frame_seq": 0, "frame": [W, H], "elements": [*long, box]}), app="WhatsApp")
    assert images and "#60 textarea" in messages[1].content
