"""Webhook idempotency: a replayed Linq webhook must not re-run the conversation (review B6)."""

from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from transfer_pal.app import create_app
from transfer_pal.linq import parse_linq_webhook
from transfer_pal.store import InMemoryStore, SqliteStore

from .conftest import make_services
from .test_conversation import ASK, STUDENT


def _hook(text, mid):
    return {"event": "message.received", "data": {"chat_id": STUDENT, "from": STUDENT, "text": text, "message_id": mid}}


def test_message_id_is_parsed_from_common_shapes():
    assert parse_linq_webhook(_hook("hi", "m1")).message_id == "m1"
    nested = {"type": "message.received", "data": {"message": {"id": "m2", "from": "+1", "text": "hi"}}}
    assert parse_linq_webhook(nested).message_id == "m2"
    top = {"id": "evt_9", "event": "message.received", "data": {"from": "+1", "text": "hi"}}
    assert parse_linq_webhook(top).message_id == "evt_9"
    assert parse_linq_webhook({"from": "+1", "text": "hi"}).message_id is None


def test_replayed_webhook_is_ignored():
    svc = make_services()
    client = TestClient(create_app(svc))
    assert client.post("/webhooks/linq", json=_hook(ASK, "m1")).json() == {"ok": True}
    assert client.post("/webhooks/linq", json=_hook("2", "m2")).json() == {"ok": True}
    before = len(svc.messenger.outbox)
    for mid, text in (("m2", "2"), ("m1", ASK)):
        assert client.post("/webhooks/linq", json=_hook(text, mid)).json() == {"ok": True, "duplicate": True}
    assert len(svc.messenger.outbox) == before  # no stray "I don't have a list open..." text


def test_claim_message_both_stores(tmp_path):
    for store in (InMemoryStore(), SqliteStore(str(tmp_path / "s.db"))):
        assert store.claim_message("a") is True
        assert store.claim_message("a") is False
        assert store.claim_message("b") is True


def test_dedupe_survives_restart(tmp_path):
    db = str(tmp_path / "s.db")
    assert SqliteStore(db).claim_message("linq:m1") is True
    assert SqliteStore(db).claim_message("linq:m1") is False


def test_concurrent_replays_claim_once(tmp_path):
    store = SqliteStore(str(tmp_path / "s.db"))
    wins = []
    threads = [threading.Thread(target=lambda: wins.append(store.claim_message("x"))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wins.count(True) == 1


def test_server_default_store_is_a_sqlite_file():
    from transfer_pal.config import DEFAULT_DB_PATH, Settings

    assert Settings.from_env({}).db_path == DEFAULT_DB_PATH == "data/transfer-pal.db"
    assert Settings.from_env({"TRANSFER_PAL_DB": ":memory:"}).db_path == ":memory:"
    assert Settings().db_path == ":memory:"  # code-built settings (tests, demo) stay in memory


def test_plan_link_survives_restart_over_http(tmp_path):
    db = str(tmp_path / "nested" / "dir" / "pal.db")  # parent dirs are created
    first = TestClient(create_app(make_services(db_path=db)))
    first.post("/webhooks/linq", json=_hook(ASK, "m1"))
    first.post("/webhooks/linq", json=_hook("2", "m2"))
    restarted = TestClient(create_app(make_services(db_path=db)))
    page = restarted.get("/plan/plan-1")
    assert page.status_code == 200 and "ENGL 2327" in page.text
    # ...and the dedupe table survived too.
    assert restarted.post("/webhooks/linq", json=_hook("2", "m2")).json()["duplicate"] is True


def test_gitignore_keeps_local_db_out_but_tracks_fixtures():
    from pathlib import Path

    lines = (Path(__file__).resolve().parent.parent / ".gitignore").read_text().splitlines()
    assert "/data/" in lines and "data/" not in lines


def test_webhook_rejects_non_string_fields():
    # Review B8: these used to be str()-ed and processed.
    bad = [
        {"from": ["+1", "+2"], "text": "hi"},
        {"from": "+1", "text": {"a": 1}},
        {"from": "+1", "text": ["hi"]},
        {"from": {"x": 1}, "text": "hi"},
        {"from": "+1", "chat_id": True, "text": "hi"},
        {"from": "+1", "text": "   "},
        {"from": "+1" * 100, "text": "hi"},
    ]
    for payload in bad:
        assert parse_linq_webhook(payload) is None, payload
    ok = parse_linq_webhook({"from": "+1", "chat_id": 42, "text": "hi"})
    assert ok is not None and ok.chat_id == "42"


def test_rejected_payload_uses_no_contact_slot():
    svc = make_services()
    client = TestClient(create_app(svc))
    r = client.post("/webhooks/linq", json={"from": ["+1", "+2"], "text": "hi"})
    assert r.json() == {"ok": True, "ignored": True}
    assert svc.store.contact_count() == 0
