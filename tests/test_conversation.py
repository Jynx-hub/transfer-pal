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
    assert follow_up.startswith("Your plan (shareable, no login): http://localhost:8000/plan/t1.")

    plan = svc.store.get_plan("plan-1")
    assert plan.requirements[0].chosen.crn == "21002"

    # Shelled re-solve: the chosen section fills -> plan swaps and the student is told.
    changes = bot.handle_plan_event("plan-1", PlanEvent(type="section_filled", college_key="dallas", crn="21002"))
    assert len(changes) == 1
    heads_up = out.messages_for(STUDENT)[-1]
    assert heads_up.startswith("Heads up: ENGL 2327") and "/plan/t1." in heads_up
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
    assert texts[0] == ACK and "/plan/t1." in texts[-1]

    link = texts[-1].split("http://localhost:8000", 1)[1]
    page = client.get(link)
    assert page.status_code == 200 and "ENGL 2327" in page.text and "SAMPLE DATA" in page.text
    assert client.get("/plan/plan-1").status_code == 200  # legacy store ids still open
    assert client.get("/plan/nope").status_code == 404

    r = client.post("/dev/plans/plan-1/events", json={"type": "section_filled", "college_key": "dallas", "crn": "21002"})
    assert r.status_code == 200 and len(r.json()["changes"]) == 1
    assert "ENGL 2322" in client.get("/plan/plan-1").text
    new_link = client.get("/dev/outbox").json()[-1]["text"].split("http://localhost:8000", 1)[1]
    assert new_link != link and "ENGL 2322" in client.get(new_link).text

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


# --- regressions from docs/REVIEW.md ---------------------------------------------------------


def test_same_ut_course_twice_does_not_fill_a_two_course_area(svc):
    # B2: GOV 310L picked as a course, then again for the 070 core area, is still 1 of 2.
    for text in ("gov 310l online", "1", "need gov online", "2"):
        svc.bot.handle_inbound(STUDENT, STUDENT, text)
    confirm = svc.messenger.messages_for(STUDENT)[-2]
    assert "American & Texas Government (070) 1/2" in confirm
    assert "Covers: no UT core areas yet" in confirm


def test_second_pick_for_two_course_area_keeps_the_first():
    # B1: HIS 315K then HIS 315L both count toward U.S. History (060); a repeat replaces in place.
    from transfer_pal.bot import _slot_for
    from transfer_pal.models import Option, Requirement

    def req(ut, code="060"):
        o = Option(college_key="acc", college_name="ACC", course="HIST", title="t", ut_course=ut,
                   ut_core=[code], term="Spring 2027", class_search_url="u", ate_source_url="u")
        return Requirement(code=code, kind="core", label=code, chosen=o)

    reqs = [req("HIS 315K")]
    assert _slot_for(reqs, "060", "HIS 315L") is None  # room for a 2nd course: add a row
    assert _slot_for(reqs, "060", "HIS 315K") == 0  # same UT course: replace
    reqs.append(req("HIS 315L"))
    assert _slot_for(reqs, "060", "HIS 315X") == 0  # area full: replace the oldest
    assert _slot_for([req("E 316L", "040")], "040", "E 316M") == 0  # 1-course area: replace
    assert _slot_for([], "GOV 310L", "GOV 310L") is None


def test_picking_history_twice_keeps_one_row(svc):
    for text in ("need history online", "1", "need history online", "2"):
        svc.bot.handle_inbound(STUDENT, STUDENT, text)
    plan = svc.store.get_plan("plan-1")
    assert [r.chosen.college_key for r in plan.requirements] == ["dallas"]


def test_zero_or_big_number_reprompts_instead_of_help(svc):
    # B4: "0" and "10" while a list is open used to get the generic help text.
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    for text in ("0", "10", " #0 "):
        svc.bot.handle_inbound(STUDENT, STUDENT, text)
        assert svc.messenger.messages_for(STUDENT)[-1] == "Reply 1-3"
    svc.bot.handle_inbound(STUDENT, STUDENT, "2")
    assert svc.messenger.messages_for(STUDENT)[-2].startswith("Locked in #2")


def test_double_tapped_pick_builds_one_plan(svc):
    # B3: two concurrent webhooks for "2" (threadpool) made two plans and two confirmations.
    import threading
    import time

    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    publish = svc.plan_builder.publish

    def slow_publish(plan):
        time.sleep(0.05)  # a real Shelled call widens the race window
        return publish(plan)

    svc.plan_builder.publish = slow_publish
    threads = [threading.Thread(target=svc.bot.handle_inbound, args=(STUDENT, STUDENT, "2")) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    msgs = svc.messenger.messages_for(STUDENT)
    assert sum(m.startswith("Locked in") for m in msgs) == 1
    assert svc.store.get_plan("plan-2") is None
