import json
import os
import stat

from freefall.elements import ElementTable
from freefall.recipes import Recipes

STEPS = ('open "Notes"', "press cmd+n")


def test_learn_then_find_ignores_case_and_punctuation(tmp_path):
    path = tmp_path / "recipes.json"
    recipes = Recipes(path)
    assert recipes.learn("Make a NEW note!", "Notes", ['open "Notes"', "press cmd+n"]) is True
    assert recipes.find("make a new note", "notes") == STEPS
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_another_app_gives_none(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    recipes.learn("make a new note", "Notes", ["press cmd+n"])
    assert recipes.find("make a new note", "Mail") is None


def test_typed_text_and_coordinates_are_refused(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    for line in ('type "my password"', "click 10 20", "press #12", "move 5 5", "hello there",
                 "press Return then type secret", 'open "Notes" then type "secret"'):
        assert recipes.learn("send it", "Mail", [line]) is False, line
    assert recipes.learn("send it", "Mail", ["press cmd+n", 'type "x"']) is False
    assert recipes.find("send it", "Mail") is None


def test_broken_file_reads_as_empty(tmp_path):
    good = tmp_path / "good.json"
    assert Recipes(good).learn("make a new note", "Notes", ["press cmd+n"])
    broken = {
        "garbage": b"\x00\xffnot json",
        "truncated": b'[{"app": "notes", "text": "make a new',
        "empty": b"",
        "wrong_shape": b'{"recipes": []}',
        "typed_text": b'[{"app": "notes", "text": "make a new note", "lines": ["type \\"x\\""]}]',
    }
    for name, content in broken.items():
        path = tmp_path / name
        path.write_bytes(content)
        assert Recipes(path).find("make a new note", "Notes") is None, name
    os.symlink(good, tmp_path / "symlink.json")
    os.mkfifo(tmp_path / "fifo.json")
    os.link(good, tmp_path / "hardlink.json")
    for name in ("symlink.json", "fifo.json", "hardlink.json"):
        assert Recipes(tmp_path / name).find("make a new note", "Notes") is None, name


def test_learn_refuses_a_printable_key_without_cmd_control_or_option(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    for line in ("press a", "press shift+a", "press space"):
        assert recipes.learn("send it", "Mail", [line]) is False, line
    assert recipes.learn("make a new note", "Notes", ["press cmd+n"]) is True
    assert recipes.learn("go down", "Mail", ["press Return"]) is True


def test_forget_removes_it(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    recipes.learn("make a new note", "Notes", ["press cmd+n"])
    recipes.forget("Make a new note.", "NOTES")
    assert recipes.find("make a new note", "Notes") is None


def _table(*names):
    els = {i: {"role": "AXButton", "title": n} for i, n in enumerate(names, 1)}
    return ElementTable("t1", 1, 1000, 800, els)


def _chat(recipes, name, app="Messages", then=("press cmd+n",)):
    return recipes.learn(f"Open the chat with {name}", app, ['open "Messages"', f'press "{name}"', *then])


def test_two_runs_with_one_name_apart_give_a_blank_that_a_third_name_fills(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    assert _chat(recipes, "Ana") and _chat(recipes, "Pedro")
    assert recipes.find("open the chat with Maria", "Messages") is None  # exact first, and there is none
    want = ('open "Messages"', 'press "María José"', "press cmd+n")
    assert recipes.fill("Open the chat with María José!", "Messages", _table("María José", "Mail")) == want
    assert recipes.fill("open the chat with 🎉", "Messages", _table("🎉"))[1] == 'press "🎉"'
    assert recipes.fill("open the chat with Maria", "Notes", _table("Maria")) is None  # another app
    emoji = Recipes(tmp_path / "emoji.json")
    assert _chat(emoji, "🚀") and _chat(emoji, "🎉") and emoji.find("open the chat with 🚀", "Messages")
    assert emoji.fill("open the chat with 🎈", "Messages", _table("🎈")) is not None


def test_runs_that_differ_in_more_than_the_name_stay_apart(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    _chat(recipes, "Ana")
    _chat(recipes, "Pedro", then=("press cmd+f",))  # another step
    recipes.learn("send the note to Ana", "Mail", ['press "Ana"'])
    recipes.learn("send the memo to Pedro", "Mail", ['press "Pedro"'])  # two places apart
    table = _table("Maria", "Note")
    assert recipes.fill("open the chat with Maria", "Messages", table) is None
    assert recipes.fill("send the note to Maria", "Mail", table) is None
    recipes.learn("send the note to Pedro", "Mail", ['press "Pedro"'])  # of three runs, two fit together
    assert recipes.fill("send the note to Note", "Mail", table) == ('press "Note"',)  # a word of the sentence
    recipes.learn("send the note to Luis", "Mail", ['press "Luis"', "press cmd+n"])
    recipes.learn("send the note to Paco", "Mail", ['press "Paco"', "press cmd+n"])
    assert recipes.fill("send the note to Maria", "Mail", table) is None  # two blank tasks fit


def test_a_name_not_on_the_screen_is_passed_over_without_a_wait(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    _chat(recipes, "Ana")
    _chat(recipes, "Pedro")
    ask = "open the chat with Maria"
    assert recipes.fill(ask, "Messages", _table("Ana")) is None
    assert recipes.fill(ask, "Messages", _table("Maria", "Maria")) is None  # two fit
    assert recipes.fill(ask, "Messages", _table("Maria", "Maria Lopez")) is not None  # the whole name wins
    assert recipes.fill(ask, "Messages", None) is None
    assert recipes.fill("open the chat with Escape", "Messages", _table("Escape")) is None  # a key, not a name
    recipes.learn("open Safari", "Dock", ['open "Safari"'])
    recipes.learn("open Notes", "Dock", ['open "Notes"'])
    assert recipes.fill("open Maps", "Dock", None) == ('open "Maps"',)  # `open` first needs no list

def test_nothing_he_typed_is_kept_in_the_file(tmp_path):
    path = tmp_path / "recipes.json"
    recipes = Recipes(path)
    for name in ("Ana", "Pedro"):
        assert recipes.learn(f"write to {name}", "Mail", [f'type in "To" "{name} secret"']) is False
        assert recipes.learn(f"write to {name}", "Mail", [f'press "{name}"', 'type "secret"']) is False
    _chat(recipes, "Ana")
    _chat(recipes, "Pedro")
    before = path.read_bytes()
    assert recipes.fill("open the chat with Maria", "Messages", _table("Maria"))
    assert path.read_bytes() == before and b"secret" not in before
    assert {k for e in json.loads(before) for k in e} == {"app", "text", "lines"}


def test_a_blank_is_filled_only_by_somebodys_whole_name_never_the_start_of_one(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    for who in ("Ana", "Pedro"):
        recipes.learn(f"open the chat with {who}", "WhatsApp", [f'press "{who}"'])
        recipes.learn(f"delete {who}'s chat", "WhatsApp", [f'press "{who}"', 'press "Delete Chat"'])
        recipes.learn(f"reply to {who}", "Mail", [f'press "{who}"', 'press "Reply"'])
    rows = ("Hernán", "Mercedes", "Anabel", "Ana", "Ana Ruiz, see you at five", "Everyone at work", "All Inboxes")
    chats = _table(*rows)
    for said in ("her", "me", "everyone", "Ana R", "Ruiz", "Hernan"):  # a start, a middle, no accent
        assert recipes.fill(f"open the chat with {said}", "WhatsApp", chats) is None, said
    assert recipes.fill("reply to all", "Mail", chats) is None  # not "All Inboxes"
    assert recipes.fill("open the chat with Ana", "WhatsApp", _table(*rows[:3], *rows[4:])) is None  # no Ana
    for said, step in (("Ana", 'press "Ana"'), ("ana", 'press "ana"'), ("Ana Ruiz", 'press "Ana Ruiz"'),
                       ("Hernán", 'press "Hernán"'), ("Anabel", 'press "Anabel"')):
        assert recipes.fill(f"open the chat with {said}", "WhatsApp", chats) == (step,), said
    assert recipes.fill("delete Ana's chat", "WhatsApp", chats) == ('press "Ana"', 'press "Delete Chat"')
    assert recipes.fill("delete Ana\u2019s chat", "WhatsApp", chats)[0] == 'press "Ana"'
    assert recipes.fill("open the chat with Ana", "WhatsApp", _table("Ana", "Ana")) is None  # two rows
    assert recipes.fill("open the chat with Ana", "WhatsApp", _table()) is None  # an empty list


def test_the_file_is_read_again_only_after_it_changed(tmp_path, monkeypatch):
    path = tmp_path / "recipes.json"
    recipes = Recipes(path)
    for who in ("Ana", "Pedro"):
        recipes.learn(f"open the chat with {who}", "Messages", [f'press "{who}"'])
    reads, real = [], json.loads
    monkeypatch.setattr(json, "loads", lambda data: reads.append(1) or real(data))
    for _ in range(2):  # two final sentences
        assert recipes.find("open the chat with Ana", "Messages")
        assert recipes.fill("open the chat with Luis", "Messages", _table("Luis"))
    assert len(reads) == 1
    other = Recipes(path)  # another process replaces the file
    other.learn("open the chat with Luis", "Messages", ['press "Luis"'])
    reads.clear()
    assert recipes.find("open the chat with Luis", "Messages") and recipes.find("open the chat with Luis", "Messages")
    assert len(reads) == 1


def test_a_press_on_changing_page_text_is_not_learned_unless_he_said_it(tmp_path):
    recipes = Recipes(tmp_path / "recipes.json")
    for name in ("Fed holds rates steady again today", "Inbox 12", "Inbox (12)"):
        assert recipes.learn("read the news", "Safari", [f'press "{name}"']) is False, name
    assert recipes.learn("read the news", "Safari", ['press "Top story"', "press cmd+n"]) is True
    assert recipes.learn("click Fed holds rates steady again", "Safari", ['press "Fed holds rates steady again"']) is True
