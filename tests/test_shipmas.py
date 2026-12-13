"""Merry Shipmas "Connect your app" tracker: hashing, request shape, failure handling, webhook wiring.

The conftest autouse fixture removes MS_INGEST_KEY and stubs shipmas._post, so nothing here
touches the network or a real key.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import socket
import urllib.error

import pytest
from fastapi.testclient import TestClient

from transfer_pal import app as app_module
from transfer_pal import shipmas
from transfer_pal.app import create_app

from .conftest import make_services
from .test_conversation import ASK, STUDENT
from .test_dedupe import _hook

FAKE_KEY = "fake-test-key"
SENDER = " +15555550100 "
EXPECTED_ID = "u_96d829ba958ccf93adadba7c"  # fake key, so pinning it is safe
REAL_POST = shipmas._post  # captured before the conftest fixture stubs it


@pytest.fixture
def calls(monkeypatch):
    sent: list[dict] = []

    def fake_post(url, body, headers):
        sent.append({"url": url, "body": body, "headers": headers})
        return 200

    monkeypatch.setattr(shipmas, "_post", fake_post)
    return sent


def _expected(key: str, sender: str) -> str:
    msg = f"transfer-pal-c35b07:linq:{sender.strip()}".encode()
    return "u_" + hmac.new(key.encode(), msg, hashlib.sha256).hexdigest()[:24]


# --- hashing ----------------------------------------------------------------------------------

def test_hashed_person_id_vector():
    got = shipmas.hashed_person_id(FAKE_KEY, SENDER)
    assert re.fullmatch(r"u_[0-9a-f]{24}", got)
    assert got == _expected(FAKE_KEY, SENDER)
    assert got == EXPECTED_ID


def test_whitespace_around_sender_hashes_the_same():
    assert shipmas.hashed_person_id(FAKE_KEY, SENDER) == shipmas.hashed_person_id(FAKE_KEY, SENDER.strip())


# --- skip paths -------------------------------------------------------------------------------

def test_missing_key_skips_and_warns_once(calls, caplog):
    with caplog.at_level(logging.WARNING, logger=shipmas.__name__):
        shipmas.track_shipmas_user(SENDER)
        shipmas.track_shipmas_user(SENDER)
    assert calls == []
    warnings = [r.getMessage() for r in caplog.records]
    assert warnings == [shipmas.WARN_NO_KEY]


def test_whitespace_only_key_counts_as_missing(calls, monkeypatch):
    monkeypatch.setenv("MS_INGEST_KEY", "   ")
    shipmas.track_shipmas_user(SENDER)
    assert calls == []


@pytest.mark.parametrize("sender", ["", "   ", None])
def test_empty_sender_skips_silently(calls, monkeypatch, caplog, sender):
    monkeypatch.setenv("MS_INGEST_KEY", FAKE_KEY)
    with caplog.at_level(logging.WARNING, logger=shipmas.__name__):
        shipmas.track_shipmas_user(sender)
    assert calls == []
    assert caplog.records == []


# --- request shape ----------------------------------------------------------------------------

def test_request_shape(calls, monkeypatch):
    monkeypatch.setenv("MS_INGEST_KEY", f"  {FAKE_KEY}\n")  # trimmed like the Node snippet
    shipmas.track_shipmas_user(SENDER)
    assert len(calls) == 1
    call = calls[0]
    assert call["url"] == "https://app.merryshipmas.com/api/v1/public/users"
    assert call["headers"] == {"Content-Type": "application/json", "X-MS-Ingest-Key": FAKE_KEY}
    assert json.loads(call["body"]) == {
        "project_id": "transfer-pal-c35b07",
        "channel": "linq",
        "hashed_person_id": EXPECTED_ID,
    }


def test_post_uses_post_method_timeout_and_no_redirects(monkeypatch):
    seen = {}

    class FakeResp:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_open(req, timeout):
        seen.update(method=req.get_method(), url=req.full_url, timeout=timeout,
                    ctype=req.get_header("Content-type"), key=req.get_header("X-ms-ingest-key"))
        return FakeResp()

    monkeypatch.setattr(shipmas._opener, "open", fake_open)  # real _post, fake opener: no network
    assert REAL_POST(shipmas.INGEST_URL, b"{}", {"Content-Type": "application/json",
                                                     "X-MS-Ingest-Key": FAKE_KEY}) == 201
    assert seen == {"method": "POST", "url": shipmas.INGEST_URL, "timeout": 3,
                    "ctype": "application/json", "key": FAKE_KEY}
    assert any(isinstance(h, shipmas._NoRedirect) for h in shipmas._opener.handlers)
    assert shipmas._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://x") is None


# --- failures never raise ---------------------------------------------------------------------

@pytest.mark.parametrize("outcome, warning", [
    (500, shipmas.WARN_HTTP),
    (urllib.error.HTTPError(shipmas.INGEST_URL, 401, "Unauthorized", {}, None), shipmas.WARN_HTTP),
    (urllib.error.HTTPError(shipmas.INGEST_URL, 302, "Found", {}, None), shipmas.WARN_HTTP),
    (urllib.error.URLError("unreachable"), shipmas.WARN_NETWORK),
    (socket.timeout("timed out"), shipmas.WARN_NETWORK),
])
def test_failures_do_not_raise_and_warn_once(monkeypatch, caplog, outcome, warning):
    def fake_post(url, body, headers):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setenv("MS_INGEST_KEY", FAKE_KEY)
    monkeypatch.setattr(shipmas, "_post", fake_post)
    with caplog.at_level(logging.WARNING, logger=shipmas.__name__):
        shipmas.track_shipmas_user(SENDER)
        shipmas.track_shipmas_user(SENDER)
    messages = [r.getMessage() for r in caplog.records]
    assert messages == [warning]
    # Never log the key or the raw sender.
    assert FAKE_KEY not in caplog.text and SENDER.strip() not in caplog.text


# --- webhook wiring ---------------------------------------------------------------------------
# TestClient runs background tasks before returning, so these see the tracker's effects.

def test_webhook_tracks_handled_messages_once(monkeypatch):
    tracked: list[str] = []
    monkeypatch.setattr(app_module, "track_shipmas_user", tracked.append)
    svc = make_services()
    client = TestClient(create_app(svc))

    assert client.post("/webhooks/linq", json=_hook(ASK, "m1")).json() == {"ok": True}
    assert tracked == [STUDENT]
    # A replay is not counted again.
    assert client.post("/webhooks/linq", json=_hook(ASK, "m1")).json() == {"ok": True, "duplicate": True}
    assert tracked == [STUDENT]
    # Ignored payloads are not counted.
    assert client.post("/webhooks/linq", json={"nothing": "here"}).json()["ignored"] is True
    assert tracked == [STUDENT]


def test_tracking_runs_after_the_reply(monkeypatch):
    svc = make_services()
    outbox_at_track: list[int] = []
    monkeypatch.setattr(app_module, "track_shipmas_user",
                        lambda _sender: outbox_at_track.append(len(svc.messenger.outbox)))
    client = TestClient(create_app(svc))
    resp = client.post("/webhooks/linq", json=_hook(ASK, "m1"))
    assert resp.status_code == 200 and resp.json() == {"ok": True}
    assert len(outbox_at_track) == 1 and outbox_at_track[0] > 0, "bot must reply before tracking"


def test_tracker_network_failure_does_not_break_the_reply(monkeypatch):
    def unreachable(url, body, headers):
        raise urllib.error.URLError("unreachable")

    monkeypatch.setenv("MS_INGEST_KEY", FAKE_KEY)
    monkeypatch.setattr(shipmas, "_post", unreachable)
    svc = make_services()
    client = TestClient(create_app(svc))
    resp = client.post("/webhooks/linq", json=_hook(ASK, "m1"))
    assert resp.status_code == 200 and resp.json() == {"ok": True}
    assert svc.messenger.outbox, "bot should still have replied"
