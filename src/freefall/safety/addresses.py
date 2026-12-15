"""Which web addresses open without asking: only a plain one, where no data can ride."""
from __future__ import annotations

import re

from ..instant import SITES
from .words import ENDS, RISKY, words_of

KNOWN_DOMAINS = frozenset(".".join(u.split("/")[2].split(".")[-2:]) for u in SITES.values()) | {"apple.com", "bloomberg.com", "cnn.com", "espn.com"}
MAX_PATH, MAX_PAGE, MAX_LABEL, MAX_LABELS = 1, 40, 30, 4  # off the everyday list only the bare site opens unasked
PAGE_PATH = re.compile(r"(?:/@?[A-Za-z0-9_~+-]+){1,3}/?")  # no dot: a host cannot ride in it
SEARCH_URL = re.compile(  # his words to an everyday site's own search page, nothing else in the address
    r"https://([a-z0-9.-]+)/(?:s|search|results)\?(?:q|k|query|search_query)=((?:[\w+.,'-]|%20|%[89A-Fa-f][0-9A-Fa-f]){1,80})")
BARE_URL = re.compile(r"https?://([a-z0-9.-]+)((?:/[@A-Za-z0-9._~+-]*)*)")  # no query, #, %, port or capitals; @ only after a /


def _known(host: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in KNOWN_DOMAINS)


def _page(host: str, path: str) -> bool:
    """A short plain page of an everyday site; a name that acts (buy, logout) still asks."""
    return (_known(host) and len(path) <= MAX_PAGE and PAGE_PATH.fullmatch(path) is not None
            and not words_of([path]) & (RISKY | ENDS))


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
    return ((len(path) <= MAX_PATH or _page(host, path)) and len(labels) <= MAX_LABELS and not fake
            and all(0 < len(x) <= MAX_LABEL and x[:4] != "xn--" for x in labels))


def plain_address(text: str) -> bool:
    """An everyday site's own address, a bare host, or his words searched on an everyday site."""
    return text in SITES.values() or _bare(text) or _search(text)
