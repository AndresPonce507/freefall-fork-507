"""Provider failures that echo a credential never show it.

Every key here is synthetic. Bodies mimic gateways that echo the request back:
JSON messages, plain-text bodies, query strings and auth headers.
"""
import json

import pytest

from freefall.config import Config
from freefall.providers.base import ProviderError
from freefall.redact import MARK, redact

OR_KEY = "sk-or-v1-" + "0a" * 16  # synthetic keys, built at runtime
ODD_KEY = "zz9plural-z-alpha-synthetic-777"  # no known shape: only caught as a configured value


@pytest.fixture
def keys(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", OR_KEY)
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", ODD_KEY)


def test_redact_shapes_and_custom_key_env(monkeypatch):
    monkeypatch.setenv("MY_CLAUDE", "plain-value-without-shape-42")
    cfg = Config()
    cfg.set_key_env("dexter", "MY_CLAUDE")
    body = {"api_key": "ab" * 6, "note": "plain-value-without-shape-42 " + "sk-ant-api03-" + "a" * 8}
    out = redact(json.dumps(body))
    assert "ab" * 6 not in out and "plain-value-without-shape-42" not in out and "sk-ant" not in out
    assert '"note"' in out
    # ordinary words and short values stay
    assert redact("model not found (404), retry later") == "model not found (404), retry later"
    assert redact("Bearer") == "Bearer"


def test_provider_error_scrubs_its_own_message(keys):
    assert OR_KEY not in str(ProviderError(f"boom {OR_KEY}"))


@pytest.mark.parametrize("scheme", ["ApiKey", "Token", "OAuth", "Digest"])
def test_authorization_other_schemes_scrub_the_token_not_the_scheme(scheme):
    # Compat gateways echo headers back with schemes other than Bearer/Basic.
    # The scrubber must not eat the scheme word and leave the token plain.
    token = "abcdef" + "1234567890" + "secret"  # synthetic, built at runtime
    out = redact(f"upstream said Authorization: {scheme} {token} (401)")
    assert token not in out
    assert f"{scheme} {MARK}" in out


def test_jwt_is_scrubbed():
    # Synthetic three-segment shape, assembled at runtime (like the keys above)
    # so no literal token-shaped string sits in the source for secret scanners.
    jwt = ".".join([
        "eyJ" + "hbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "eyJ" + "zdWIiOiJ0ZXN0LXN1YmplY3QifQ",
        "dGVzdHNpZ25hdHVyZWR1bW15",
    ])
    out = redact(f"token rejected: {jwt} retry later")
    assert jwt not in out
    assert "token rejected:" in out and "retry later" in out


def test_longest_extra_secret_wins_over_its_prefix():
    long = "secret" + "1234567890"  # synthetic, built at runtime
    out = redact(f"a {long} b", extra=[long[:9], long])
    assert long not in out
    assert "4567890" not in out
    assert out == f"a {MARK} b"


@pytest.mark.parametrize("scheme", ["CustomScheme", "Foo", "x"])
def test_unknown_authorization_scheme_never_leaves_its_token(scheme):
    # A scheme the scrubber does not know cannot be told apart from the token,
    # so nothing of the value may survive (a long scheme used to be eaten
    # itself, leaving the token plain).
    token = "abcdef" + "1234567890" + "secret"  # synthetic, built at runtime
    out = redact(f"upstream said Authorization: {scheme} {token} (401)")
    assert token not in out
    assert MARK in out
