"""Which web addresses and mail links open without asking: only a plain one, where no data can ride."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl

from ..instant import SITES
from .verdict import Verdict, allow, ask
from .words import ENDS, RISKY, words_of

ADDRESS = re.compile(r"\s*(https?|mailto):", re.IGNORECASE)
LOCAL = re.compile(r"(?:localhost|127\.0\.0\.1)(?::\d{2,5})?/?", re.IGNORECASE)  # his own machine's dev server, nothing after it
MAIL_FIELDS = frozenset({"to", "cc", "bcc", "subject", "body"})
KNOWN_DOMAINS = frozenset(".".join(u.split("/")[2].split(".")[-2:]) for u in SITES.values()) | {"apple.com"}
NEWS = frozenset({"bbc.com", "reuters.com", "npr.org", "nytimes.com", "washingtonpost.com", "wsj.com", "theguardian.com", "bloomberg.com", "cnn.com", "espn.com"})
ACCOUNTY = re.compile(r"account|log-?in|sign-?in|subscri|setting|profile|billing|password|register|member|secure|auth", re.IGNORECASE)
MAX_PATH, MAX_PAGE, MAX_LABEL, MAX_LABELS = 1, 40, 30, 4  # off the everyday list only the bare site opens unasked
PAGE_PATH = re.compile(r"(?:/@?[A-Za-z0-9_~+-]+){1,3}/?")  # no dot: a host cannot ride in it
SEARCH_URL = re.compile(  # his words to an everyday site's own search page, nothing else in the address
    r"https://([a-z0-9.-]+)/(?:s|search|results)\?(?:q|k|query|search_query)=((?:[\w+.,'-]|%20|%[89A-Fa-f][0-9A-Fa-f]){1,80})")
PLAIN_HOST = re.compile(r"(?:www\.)?[a-z0-9-]+\.[a-z]{2,}|[a-z0-9-]+\.(?:co|com|org|gov|ac)\.[a-z]{2}")  # off the everyday list a subdomain could carry data
BARE_URL = re.compile(r"https?://([a-z0-9.-]+)((?:/[@A-Za-z0-9._~+-]*)*)")  # no query, #, %, port or capitals; @ only after a /


def _known(host: str) -> bool:
    """An everyday site; a news site only by its own address (its account host or any other subdomain asks)."""
    d = ".".join(host.split(".")[-2:])
    if d in NEWS:
        return host in (d, "www." + d)
    return any(host == d or host.endswith("." + d) for d in KNOWN_DOMAINS)


def _page(host: str, path: str) -> bool:
    """A short plain page of an everyday site; a name that acts (buy, logout) still asks."""
    return (_known(host) and len(path) <= MAX_PAGE and PAGE_PATH.fullmatch(path) is not None
            and not words_of([path]) & (RISKY | ENDS) and not (host.removeprefix("www.") in NEWS and ACCOUNTY.search(path)))


def _search(url: str) -> bool:
    m = SEARCH_URL.fullmatch(url)
    return bool(m) and _known(m[1])


def _bare(url: str) -> bool:
    """No data can ride in it: a short plain host and no path; a known site's name inside another host is a look-alike."""
    m = BARE_URL.fullmatch(url)
    if not m:
        return False
    host, path = m.groups()
    labels = host.split(".")
    fake = any(d in host and not (host == d or host.endswith("." + d)) for d in KNOWN_DOMAINS)
    return ((len(path) <= MAX_PATH or _page(host, path)) and len(labels) <= MAX_LABELS and (_known(host) or PLAIN_HOST.fullmatch(host)) and not fake
            and all(0 < len(x) <= MAX_LABEL and x[:4] != "xn--" for x in labels))


def plain_address(text: str) -> bool:
    """An everyday site's own address, a bare host, or his words searched on an everyday site."""
    return text in SITES.values() or _bare(text) or _search(text)


def judge_address(text: str, scheme: str) -> Verdict:
    if scheme == "mailto":
        query = re.sub(r"[;#]", "&", text.partition("?")[2])  # ; and # can start a field too
        if {k.lower() for k, _ in parse_qsl(query, keep_blank_values=True)} <= MAIL_FIELDS:
            return allow()
        return Verdict("deny", "a mail link may only set to, cc, bcc, subject and body", backend="offline")
    if plain_address(text):
        return allow()
    return ask(f"Open {re.split('[?#]', text.partition('://')[2])[0]}?\n{text}")


def address_text(text: str) -> Verdict | None:
    """A web address typed in the address bar, with or without one Return: judged like the open it stands for; None for a search."""
    t = re.sub(r"(?:\r\n|\r|\n)\Z", "", re.sub(r"[\u3002\uff0e\uff61]", ".", text), count=1).strip(" ")  # Chrome trims spaces and reads these as a dot
    if not (re.search(r"[./:]", t) and not re.search(r"\s", t)):
        return None
    if LOCAL.fullmatch(t):
        return allow()
    scheme, host, rest = re.match(r"(https?://)?([^/]*)(.*)", t, re.IGNORECASE).groups()
    return judge_address((scheme or "https://").lower() + (host.lower() if host.isascii() else host) + rest, "https")
