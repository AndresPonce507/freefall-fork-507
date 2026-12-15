"""Accents off: the text decomposed, then its combining marks dropped."""
import unicodedata


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
