"""How well the words he said match the words of a name: the one scoring rule of the matcher."""

from __future__ import annotations

from collections.abc import Sequence


def _stem(word: str) -> str:
    return word.removesuffix("s")


def _match_score(words: Sequence[str], name_words: Sequence[str]) -> float:
    """1.0 exact, 0.9 one slipped letter, 0.55 to 1.0 when every spoken word is in the name, else 0."""
    if not words or not name_words:
        return 0.0
    said, named = "".join(words), "".join(name_words)
    if said == named:
        return 1.0
    if len(said) >= 6 and _one_slip(said, named):
        return 0.9
    if not _each_word_found(words, name_words):
        return 0.0
    return 0.55 + 0.45 * (len(words) / len(name_words))


def _each_word_found(words: Sequence[str], name_words: Sequence[str]) -> bool:
    unused = list(name_words)
    for word in words:
        match = next((u for u in unused if _same_word(word, u)), None)
        if match is None:
            return False
        unused.remove(match)
    return True


def _same_word(a: str, b: str) -> bool:
    return a == b or a + "s" == b or b + "s" == a


def _one_slip(a: str, b: str) -> bool:
    """One letter changed, swapped with its neighbour, dropped or added inside: "deleted" is not "delete"."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] - diff[0] == 1 and a[diff[0] : diff[1] + 1][::-1] == b[diff[0] : diff[1] + 1])
    short, long = sorted((a, b), key=len)
    if len(long) - len(short) != 1 or long.startswith(short) or long.endswith(short):
        return False
    return any(long[:i] + long[i + 1 :] == short for i in range(1, len(long) - 1))
