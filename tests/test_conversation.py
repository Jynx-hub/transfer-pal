from __future__ import annotations

import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from transfer_pal.app import create_app
from transfer_pal.bot import ACK
from transfer_pal.linq import contains_link
from transfer_pal.models import PlanEvent
from transfer_pal.store import SqliteStore

from .conftest import make_services

STUDENT = "+15125550123"
ASK = "need a humanities credit for UT, fully online at Dallas College this spring, cheapest"


def test_full_conversation(svc):
    bot, out = svc.bot, svc.messenger

    bot.handle_inbound(STUDENT, STUDENT, ASK)
    msgs = out.messages_for(STUDENT)
    assert msgs[0] == ACK  # immediate ack, first outbound, no link
    assert not contains_link(msgs[0])
    options = msgs[1]
    assert "ATE says" in options and "https://" in options  # always cites the source
    assert "1) ENGL 2322" in options and "2) ENGL 2327" in options and "3) ENGL 2332" in options
    assert options.rstrip().endswith("Reply 1-3")
    assert "$237" in options and "$251" in options and "$262" in options

    bot.handle_inbound(STUDENT, STUDENT, "2")
    msgs = out.messages_for(STUDENT)
    confirm, follow_up = msgs[2], msgs[3]
    assert "Locked in #2: ENGL 2327" in confirm
    assert "Covers: Humanities (040)" in confirm
    assert "Still missing:" in confirm and "U.S. History (060)" in confirm
    assert not contains_link(confirm)  # the plan link comes in the follow-up
    assert follow_up == "Your plan (shareable, no login): http://localhost:8000/plan/plan-1"

    plan = svc.store.get_plan("plan-1")
    assert plan.requirements[0].chosen.crn == "21002"

    # Shelled re-solve: the chosen section fills -> plan swaps and the student is told.
    changes = bot.handle_plan_event("plan-1", PlanEvent(type="section_filled", college_key="dallas", crn="21002"))
    assert len(changes) == 1
    heads_up = out.messages_for(STUDENT)[-1]
    assert heads_up.startswith("Heads up: ENGL 2327") and "/plan/plan-1" in heads_up
    assert svc.store.get_plan("plan-1").revision == 2
    assert svc.plan_builder.published == [("plan-1", 1), ("plan-1", 2)]


def test_choice_out_of_range_and_without_list(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "2")
    assert "first" in svc.messenger.messages_for(STUDENT)[-1]
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "7")
    assert svc.messenger.messages_for(STUDENT)[-1] == "Reply 1-3"


def test_counts_at_ut(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "does HIST 1301 at Lone Star count at UT?")
    reply = svc.messenger.messages_for(STUDENT)[-1]
    assert reply.startswith("ATE says HIST 1301") and "HIS 315K" in reply and "Source: https://" in reply

    svc.bot.handle_inbound(STUDENT, STUDENT, "does HUMA 1301 at ACC count at UT?")
    assert "no UT equivalent" in svc.messenger.messages_for(STUDENT)[-1]

    svc.bot.handle_inbound(STUDENT, STUDENT, "does ZZZZ 9999 at ACC count at UT?")
    assert "won't guess" in svc.messenger.messages_for(STUDENT)[-1]


def test_unknown_college_is_not_guessed(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "humanities online at Foothill College")
    msgs = svc.messenger.messages_for(STUDENT)
    assert msgs[0] == ACK and "won't guess" in msgs[1]


def test_out_of_state_school_gets_link_not_price(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "humanities credit at Santa Monica College")
    reply = svc.messenger.messages_for(STUDENT)[-1]
    assert "ENGL 6" in reply and "E 316M" in reply
    assert "$" not in reply
    assert "https://www.smc.edu" in reply and reply.endswith("Reply 1")


def test_status_after_plan(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "1")
    svc.bot.handle_inbound(STUDENT, STUDENT, "what's left?")
    msgs = svc.messenger.messages_for(STUDENT)
    assert msgs[-2].startswith("Covered: Humanities (040)") and msgs[-1].startswith("Plan: http")


def test_conversation_survives_restart_with_sqlite(tmp_path):
    db = str(tmp_path / "pal.db")
    first = make_services(db_path=db)
    first.bot.handle_inbound(STUDENT, STUDENT, ASK)
    second = make_services(db_path=db)  # new process, same DB
    assert isinstance(second.store, SqliteStore)
    second.bot.handle_inbound(STUDENT, STUDENT, "3")
    assert second.messenger.messages_for(STUDENT)[0].startswith("Locked in #3")


# --- HTTP ------------------------------------------------------------------------------------


def _webhook(text, chat=STUDENT):
    return {"event": "message.received", "data": {"chat_id": chat, "from": chat, "text": text}}


def test_webhook_to_plan_page_over_http():
    svc = make_services()
    client = TestClient(create_app(svc))
    assert client.get("/health").json() == {"ok": True, "mode": "mock"}

    assert client.post("/webhooks/linq", json=_webhook(ASK)).json() == {"ok": True}
    assert client.post("/webhooks/linq", json=_webhook("2")).json() == {"ok": True}
    texts = [m["text"] for m in client.get("/dev/outbox").json()]
    assert texts[0] == ACK and texts[-1].endswith("/plan/plan-1")

    page = client.get("/plan/plan-1")
    assert page.status_code == 200 and "ENGL 2327" in page.text and "SAMPLE DATA" in page.text
    assert client.get("/plan/nope").status_code == 404

    r = client.post("/dev/plans/plan-1/events", json={"type": "section_filled", "college_key": "dallas", "crn": "21002"})
    assert r.status_code == 200 and len(r.json()["changes"]) == 1
    assert "ENGL 2322" in client.get("/plan/plan-1").text

    assert client.post("/webhooks/linq", json={"event": "message.delivered"}).json()["ignored"] is True


def test_webhook_signature_enforced_when_secret_set():
    secret = "fake-secret-for-tests"
    svc = make_services(linq_webhook_secret=secret)
    client = TestClient(create_app(svc))
    body = json.dumps(_webhook("hi")).encode()
    assert client.post("/webhooks/linq", content=body, headers={"x-linq-signature": "bad"}).status_code == 401
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    r = client.post("/webhooks/linq", content=body, headers={"x-linq-signature": sig, "content-type": "application/json"})
    assert r.status_code == 200
    assert svc.messenger.messages_for(STUDENT)
