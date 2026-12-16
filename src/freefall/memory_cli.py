"""freefall memory | memory delete <his words>: what it learned to do without Claude."""
from __future__ import annotations

from pathlib import Path

from .recipes import Recipes


def register(sub) -> None:
    sp = sub.add_parser("memory", help="list what it learned to do without Claude, or delete one task")
    sp.add_argument("words", nargs="*", help='delete "<his words>"')
    sp.set_defaults(func=cmd_memory)


def cmd_memory(args) -> int:
    recipes = Recipes(Path.home() / ".freefall" / "recipes.json")
    if args.words[:1] == ["delete"] and len(args.words) > 1:
        said = " ".join(args.words[1:])
        gone = recipes.forget_all(said)
        print(f"deleted {gone} remembered task{'s' * (gone != 1)} for “{said}”")
        return 0 if gone else 1
    if args.words:
        print('usage: freefall memory | memory delete "<his words>"')
        return 2
    for app, text, lines in recipes.items():
        print(f"{app}: {text}  ->  {'; '.join(lines)}")
    return 0
