"""C12: the brain proves it holds the app's token; the token itself is never sent or logged."""

import asyncio
import json
import logging

import pytest

from freefall.config import Config
from freefall.server.session import Session

TOKEN = "ab" * 32
PROOF = "bddb631b136e7e9d17c37c2e1cebe3cad78caf64e7ec2919bc9db18f37e3e0f7"  # the Swift tests pin the same literal


class Wire(list):
    async def send(self, msg):
        self.append(msg)


def create(data):
    wire = Wire(); asyncio.run(Session(Config(provider="fake", decider="fake"), wire).create(data))
    return wire, json.loads(wire[0])["data"]


def test_proof_is_hmac_of_this_nonce_only(monkeypatch):
    monkeypatch.setenv("FREEFALL_APP_TOKEN", TOKEN)
    assert create({"nonce": "nonce-1"})[1]["proof"] == PROOF
    assert create({"nonce": "nonce-2"})[1]["proof"] != PROOF


def test_no_token_or_no_nonce_means_no_proof_and_the_token_never_leaves(monkeypatch, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    monkeypatch.delenv("FREEFALL_APP_TOKEN", raising=False)
    assert "proof" not in create({"nonce": "n"})[1]
    monkeypatch.setenv("FREEFALL_APP_TOKEN", TOKEN)
    assert "proof" not in create({})[1]
    sent, data = create({"nonce": "n"})
    assert "proof" in data
    assert TOKEN not in "".join(sent) + caplog.text + "".join(capsys.readouterr())
    with pytest.raises(ValueError):
        create({"nonce": 5})
