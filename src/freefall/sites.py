"""Web addresses he says out loud, and the everyday sites by the name people say."""
from __future__ import annotations

import re

_GO = re.compile(r"^(?:go|navigate)\s+to\s+(.+)$", re.IGNORECASE)
# A web address he names: labels and a known ending; "dot" between words is ".". A browser by its spoken name.
ENDINGS = "com|org|net|io|ai|co|dev|app|gov|edu|tv|me|info|pa|es|uk|mx|de|fr|br|ar|cl|pe"
BROWSERS = {"chrome": "Google Chrome", "google chrome": "Google Chrome", "safari": "Safari", "firefox": "Firefox", "arc": "Arc",
            "edge": "Microsoft Edge", "brave": "Brave Browser", "opera": "Opera"}
_DOT = re.compile(rf"\s+dot\s+(?=(?:{ENDINGS})\b)", re.IGNORECASE)
_SPOKEN_HOST = re.compile(  # "open chat gpt dot com": the words before "dot" are one name
    rf"^((?:(?:go|navigate)\s+to\s+|open\s+|take\s+me\s+to\s+|visit\s+)?)(?!(?:the|a|an|my|this|go|navigate|open|take|visit)\b)([a-z0-9]+\s+[a-z0-9]+)(?=\s+dot\s+(?:{ENDINGS})\b)", re.IGNORECASE)
_VISIT = re.compile(
    rf"^(?:(?:go|navigate)\s+to\s+|open\s+|take\s+me\s+to\s+|visit\s+)?(?:https?://)?((?:[a-z0-9-]+\.)+(?:{ENDINGS})(?:/[\w.~+-]*)*)"
    rf"(?:\s+(?:on|in|with|using)\s+(?:the\s+)?({'|'.join(BROWSERS)})(?:\s+browser)?)?$", re.IGNORECASE)
# Everyday sites, by the name people say. One table: add a row, not a phrase.
SITES = {
    "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "google docs": "https://docs.google.com", "google drive": "https://drive.google.com",
    "google sheets": "https://docs.google.com/spreadsheets", "google slides": "https://docs.google.com/presentation",
    "google calendar": "https://calendar.google.com", "google maps": "https://maps.google.com",
    "bloomberg": "https://www.bloomberg.com", "cnn": "https://www.cnn.com", "bbc": "https://www.bbc.com", "espn": "https://www.espn.com",
    "reuters": "https://www.reuters.com", "npr": "https://www.npr.org", "new york times": "https://www.nytimes.com",
    "washington post": "https://www.washingtonpost.com", "wall street journal": "https://www.wsj.com", "guardian": "https://www.theguardian.com",
    "google translate": "https://translate.google.com", "youtube": "https://www.youtube.com",
    "whatsapp web": "https://web.whatsapp.com", "slack web": "https://app.slack.com",
    "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com", "github": "https://github.com", "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.com", "wikipedia": "https://www.wikipedia.org", "reddit": "https://www.reddit.com",
}


def visit(s: str) -> tuple[str, str] | None:
    """"go to bloomberg dot com on chrome": what to open, and the address to open after it when a browser is named ("" when none)."""
    if (m := _GO.match(s)) and m[1].strip().lower() in SITES:
        return SITES[m[1].strip().lower()], ""
    if not (site := _VISIT.match(_DOT.sub(".", _SPOKEN_HOST.sub(lambda m: m[1] + m[2].replace(" ", ""), s)))):
        return None
    host, _, path = site[1].partition("/")
    url = f"https://{host.lower()}" + (f"/{path}" if path else "")
    return (BROWSERS[site[2].lower()], url) if site[2] else (url, "")
