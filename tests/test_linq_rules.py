from __future__ import annotations

import hashlib
import hmac

import pytest

from transfer_pal.bot import ACK
from transfer_pal.linq import (
    MAX_CONTACTS,
    ContactLimitExceeded,
    FirstMessageHasLink,
    LinqSandboxGuard,
    MockAdapter,
    UserMustTextFirst,
    contains_link,
    parse_linq_webhook,
    verify_linq_signature,
)
from transfer_pal.store import InMemoryStore, SqliteStore


@pytest.fixture(params=["memory", "sqlite"])
def adapter(request, tmp_path):
    store = InMemoryStore() if request.param == "memory" else SqliteStore(str(tmp_path / "t.db"))
    return MockAdapter(LinqSandboxGuard(store))


def test_user_must_text_first(adapter):
    with pytest.raises(UserMustTextFirst):
        adapter.send("chat-1", "hello there")
    assert adapter.outbox == []


def test_first_outbound_cannot_contain_link(adapter):
    adapter.receive("chat-1", "+15125550001")
    with pytest.raises(FirstMessageHasLink):
        adapter.send("chat-1", "see https://example.com")
    assert adapter.outbox == []
    adapter.send("chat-1", "no link here")
    adapter.send("chat-1", "now a link is fine: https://example.com")
    assert len(adapter.outbox) == 2


def test_link_rule_is_per_chat(adapter):
    adapter.receive("chat-1", "+15125550001")
    adapter.receive("chat-2", "+15125550002")
    adapter.send("chat-1", "hi")
    with pytest.raises(FirstMessageHasLink):
        adapter.send("chat-2", "www.utexas.edu")


def test_contact_limit(adapter):
    for n in range(MAX_CONTACTS):
        adapter.receive(f"chat-{n}", f"+1512555{n:04d}")
    adapter.receive("chat-0", "+15125550000")  # existing contacts still allowed
    with pytest.raises(ContactLimitExceeded):
        adapter.receive("chat-new", "+15129999999")


@pytest.mark.parametrize(
    "text,expected",
    [
        ("https://x.y/z", True),
        ("http://localhost:8000/plan/abc", True),
        ("www.dallascollege.edu", True),
        ("check utexas.edu/ate", True),
        (ACK, False),
        ("Reply 1-3", False),
        ("ENGL 2322 @ Dallas College: $237", False),
    ],
)
def test_contains_link(text, expected):
    assert contains_link(text) is expected


def test_bot_never_violates_rules_on_first_message(svc):
    """Every kind of first text gets a link-free first reply."""
    for i, text in enumerate([
        "hi",
        "need a humanities credit online",
        "does HIST 11 at Santa Monica College count at UT?",
        "2",
        "what's left",
        "humanities at Foothill College",
    ]):
        chat = f"+1512000{i:04d}"
        svc.bot.handle_inbound(chat, chat, text)
        first = svc.messenger.messages_for(chat)[0]
        assert not contains_link(first), (text, first)


def test_bot_ignores_101st_contact(svc):
    for n in range(MAX_CONTACTS):
        svc.messenger.receive(f"c{n}", f"+1{n:010d}")
    assert svc.bot.handle_inbound("new", "+19999999999", "hi") is False
    assert svc.messenger.messages_for("new") == []


def test_webhook_parsing_shapes():
    nested = {"event": "message.received", "data": {"chat_id": "c1", "from": "+1512", "text": "hi"}}
    assert parse_linq_webhook(nested).text == "hi"
    flat = {"from": "+1512", "body": "yo"}
    msg = parse_linq_webhook(flat)
    assert msg.chat_id == "+1512" and msg.text == "yo"
    parts = {"type": "message.received", "data": {"chat": {"id": "c2"}, "sender": "+1", "parts": [{"value": "a"}]}}
    assert parse_linq_webhook(parts).chat_id == "c2"
    assert parse_linq_webhook({"event": "message.delivered", "data": {"from": "+1", "text": "x"}}) is None
    assert parse_linq_webhook({"event": "message.received", "data": {"is_from_me": True, "from": "+1", "text": "x"}}) is None


def test_signature():
    body = b'{"a":1}'
    secret = "fake-secret-for-tests"
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_linq_signature(body, {"X-Linq-Signature": sig}, secret)
    assert verify_linq_signature(body, {"x-linq-signature": "sha256=" + sig}, secret)
    assert not verify_linq_signature(body, {"X-Linq-Signature": "deadbeef"}, secret)
    assert not verify_linq_signature(body, {}, secret)
