"""Accents off: the text decomposed, then its combining marks dropped. Hidden characters off: what a person sees."""
import unicodedata

BLANK = frozenset("\u2800\u3164\u115f\u1160\uffa0")  # letters by name that draw nothing


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def seen(text: str) -> str:
    """Hidden characters inside a word go ("C\\x07errar"); a tab, a line break or any wide space is one space."""
    kept = (" " if c in "\t\n\r\v\f\x85" or unicodedata.category(c)[0] == "Z" else c for c in text)
    return "".join(c for c in kept if unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cn", "Cs") and c not in BLANK)
