"""Linq iMessage Partner API v3: webhook signatures, inbound envelopes, sends, hybrid data mode."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

import httpx
from fastapi.testclient import TestClient

from transfer_pal.app import create_app
from transfer_pal.ate import CachedAteAdapter, FixtureAteAdapter
from transfer_pal.config import Settings
from transfer_pal.linq import LinqAdapter, LinqSandboxGuard, parse_linq_webhook, verify_linq_signature
from transfer_pal.luxor import MockLuxorBrowser
from transfer_pal.services import build_services
from transfer_pal.store import InMemoryStore

LINQ_BASE = "https://api.linqapp.com/api/partner/v3"
SECRET = "whsec_" + base64.b64encode(os.urandom(32)).decode()
NOW = 1_800_000_000
BODY = b'{"event_type":"message.received"}'

NEW_ENVELOPE = {
    "event_type": "message.received",
    "event_id": "evt-123",
    "webhook_version": "2026-02-03",
    "data": {
        "chat": {"id": "6f1c1e1a-0000-4000-8000-000000000001", "is_group": False},
        "id": "9a7b6c5d-0000-4000-8000-000000000002",
        "direction": "inbound",
        "sender_handle": {"handle": "+12025550123", "is_me": False},
        "parts": [{"type": "text", "value": "Hello!"}],
    },
}
OLD_ENVELOPE = {
    "event_type": "message.received",
    "event_id": "evt-456",
    "webhook_version": "2025-01-01",
    "data": {
        "chat_id": "chat-old-1",
        "from": "+12025550199",
        "is_from_me": False,
        "message": {"id": "msg-old-1", "parts": [{"type": "text", "value": "Hello!"}]},
    },
}


def _sign(body: bytes, msg_id: str = "msg_1", ts: int = NOW, secret: str = SECRET) -> str:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    digest = hmac.new(key, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def _headers(body: bytes, msg_id: str = "msg_1", ts: int = NOW, sig: str | None = None) -> dict:
    return {
        "webhook-id": msg_id,
        "webhook-timestamp": str(ts),
        "webhook-signature": sig or _sign(body, msg_id, ts),
    }


# --- signature verification -------------------------------------------------------------------

def test_standard_webhooks_signature_accepted():
    assert verify_linq_signature(BODY, _headers(BODY), SECRET, now=NOW)
    # Header names are case-insensitive.
    upper = {k.title(): v for k, v in _headers(BODY).items()}
    assert verify_linq_signature(BODY, upper, SECRET, now=NOW + 299)


def test_tampered_body_rejected():
    assert not verify_linq_signature(BODY + b" ", _headers(BODY), SECRET, now=NOW)


def test_wrong_id_rejected():
    headers = _headers(BODY)
    headers["webhook-id"] = "msg_2"
    assert not verify_linq_signature(BODY, headers, SECRET, now=NOW)


def test_stale_or_future_timestamp_rejected():
    assert not verify_linq_signature(BODY, _headers(BODY), SECRET, now=NOW + 301)
    assert not verify_linq_signature(BODY, _headers(BODY), SECRET, now=NOW - 301)
    headers = _headers(BODY)
    headers["webhook-timestamp"] = "not-a-number"
    assert not verify_linq_signature(BODY, headers, SECRET, now=NOW)


def test_multiple_space_separated_signatures():
    other = "whsec_" + base64.b64encode(os.urandom(32)).decode()
    sig = f"v1,{base64.b64encode(b'x' * 32).decode()} {_sign(BODY, secret=other)} {_sign(BODY)}"
    assert verify_linq_signature(BODY, _headers(BODY, sig=sig), SECRET, now=NOW)
    only_wrong = f"v1,{base64.b64encode(b'x' * 32).decode()} {_sign(BODY, secret=other)}"
    assert not verify_linq_signature(BODY, _headers(BODY, sig=only_wrong), SECRET, now=NOW)
    # A non-v1 version is never accepted, even with the right digest.
    assert not verify_linq_signature(BODY, _headers(BODY, sig=_sign(BODY).replace("v1,", "v2,")), SECRET, now=NOW)


def test_legacy_headers_still_work_without_webhook_signature():
    hexsig = hmac.new(SECRET.encode(), BODY, hashlib.sha256).hexdigest()
    assert verify_linq_signature(BODY, {"X-Webhook-Signature": hexsig}, SECRET)
    assert verify_linq_signature(BODY, {"X-Linq-Signature": "sha256=" + hexsig}, SECRET)
    assert not verify_linq_signature(BODY + b"x", {"X-Webhook-Signature": hexsig}, SECRET)
    # A present-but-bad Standard Webhooks signature is not rescued by a valid legacy one.
    bad = {"webhook-id": "m", "webhook-timestamp": str(NOW), "webhook-signature": "v1,AAAA",
           "x-webhook-signature": hexsig}
    assert not verify_linq_signature(BODY, bad, SECRET, now=NOW)


def test_missing_headers_rejected():
    assert not verify_linq_signature(BODY, {}, SECRET, now=NOW)
    for missing in ("webhook-id", "webhook-timestamp"):
        headers = _headers(BODY)
        del headers[missing]
        assert not verify_linq_signature(BODY, headers, SECRET, now=NOW)
    assert not verify_linq_signature(BODY, _headers(BODY), "", now=NOW)


# --- inbound envelopes ------------------------------------------------------------------------

def test_parses_2026_02_03_envelope():
    msg = parse_linq_webhook(NEW_ENVELOPE)
    assert msg.chat_id == "6f1c1e1a-0000-4000-8000-000000000001"
    assert msg.sender == "+12025550123"
    assert msg.text == "Hello!"
    assert msg.message_id == "9a7b6c5d-0000-4000-8000-000000000002"


def test_parses_2025_01_01_envelope():
    msg = parse_linq_webhook(OLD_ENVELOPE)
    assert (msg.chat_id, msg.sender, msg.text, msg.message_id) == (
        "chat-old-1", "+12025550199", "Hello!", "msg-old-1"
    )


def test_message_id_falls_back_to_event_id():
    payload = json.loads(json.dumps(NEW_ENVELOPE))
    del payload["data"]["id"]
    assert parse_linq_webhook(payload).message_id == "evt-123"


def test_other_events_and_our_own_sends_are_ignored():
    for event in ("message.sent", "message.delivered", "message.read", "message.failed", "reaction.added"):
        payload = json.loads(json.dumps(NEW_ENVELOPE))
        payload["event_type"] = event
        assert parse_linq_webhook(payload) is None, event
    outbound = json.loads(json.dumps(NEW_ENVELOPE))
    outbound["data"]["direction"] = "outbound"
    assert parse_linq_webhook(outbound) is None
    is_me = json.loads(json.dumps(NEW_ENVELOPE))
    is_me["data"]["sender_handle"]["is_me"] = True
    assert parse_linq_webhook(is_me) is None
    from_me = json.loads(json.dumps(OLD_ENVELOPE))
    from_me["data"]["is_from_me"] = True
    assert parse_linq_webhook(from_me) is None


def test_non_text_parts_are_skipped():
    payload = json.loads(json.dumps(NEW_ENVELOPE))
    payload["data"]["parts"] = [{"type": "media", "url": "https://x/y.png"}, {"type": "text", "value": "hi"}]
    assert parse_linq_webhook(payload).text == "hi"


# --- sending ----------------------------------------------------------------------------------

def test_linq_adapter_posts_v3_message_parts():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202, json={"ok": True})

    store = InMemoryStore()
    guard = LinqSandboxGuard(store)
    adapter = LinqAdapter(guard, LINQ_BASE + "/", "fake-key", client=httpx.Client(transport=httpx.MockTransport(handler)))
    adapter.receive("chat-1", "+12025550123")
    adapter.send("chat-1", "Hi there")
    (req,) = seen
    assert req.method == "POST"
    assert str(req.url) == f"{LINQ_BASE}/chats/chat-1/messages"
    assert req.headers["authorization"] == "Bearer fake-key"
    assert json.loads(req.content) == {"message": {"parts": [{"type": "text", "value": "Hi there"}]}}


# --- hybrid data mode + endpoint --------------------------------------------------------------

def _real_sample_settings(**overrides) -> Settings:
    return Settings(mode="real", data_source="sample", linq_api_base=LINQ_BASE,
                    linq_api_key="fake-key", linq_webhook_secret=SECRET, **overrides)


def test_settings_reads_transfer_pal_data():
    assert Settings.from_env({}).data_source == "live"
    s = Settings.from_env({"TRANSFER_PAL_MODE": "real", "TRANSFER_PAL_DATA": "Sample"})
    assert s.data_source == "sample" and s.uses_sample_data and not s.is_mock
    assert not Settings.from_env({"TRANSFER_PAL_MODE": "real"}).uses_sample_data


def test_real_mode_with_sample_data_uses_linq_and_fixtures():
    svc = build_services(_real_sample_settings(ate_cache_ttl_hours=0))
    assert isinstance(svc.messenger, LinqAdapter)
    assert isinstance(svc.browser, MockLuxorBrowser)
    assert isinstance(svc.ate, FixtureAteAdapter)
    assert svc.plan_builder._mock is True  # plan pages keep the sample-data badge
    assert isinstance(build_services(_real_sample_settings()).ate, CachedAteAdapter)


def test_signed_webhook_in_real_mode_replies_over_linq():
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append({"url": str(request.url), "body": json.loads(request.content)})
        return httpx.Response(202, json={"ok": True})

    svc = build_services(_real_sample_settings())
    svc.messenger._client = httpx.Client(transport=httpx.MockTransport(handler))  # no network
    client = TestClient(create_app(svc))
    body = json.dumps(NEW_ENVELOPE).encode()
    ts = int(time.time())

    resp = client.post("/webhooks/linq", content=body, headers=_headers(body, "msg_live", ts))
    assert resp.status_code == 200 and resp.json() == {"ok": True}
    assert sent, "bot should have replied through Linq"
    chat = NEW_ENVELOPE["data"]["chat"]["id"]
    assert all(s["url"] == f"{LINQ_BASE}/chats/{chat}/messages" for s in sent)
    assert sent[0]["body"]["message"]["parts"][0]["type"] == "text"

    tampered = client.post("/webhooks/linq", content=body + b" ", headers=_headers(body, "msg_live", ts))
    assert tampered.status_code == 401
    assert client.post("/webhooks/linq", content=body).status_code == 401


def test_real_mode_without_secret_is_503():
    svc = build_services(Settings(mode="real", data_source="sample", linq_api_base=LINQ_BASE,
                                  linq_api_key="fake-key"))
    resp = TestClient(create_app(svc)).post("/webhooks/linq", json=NEW_ENVELOPE)
    assert resp.status_code == 503
