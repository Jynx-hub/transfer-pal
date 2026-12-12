"""Residency-aware pricing with one follow-up question (TASKS Day 5). Rates are SAMPLE DATA."""

from __future__ import annotations

import pytest

from transfer_pal.bot import RESIDENCY_ASK
from transfer_pal.catalog import get_college
from transfer_pal.models import Option
from transfer_pal.parsing import RuleBasedParser
from transfer_pal.pricing import detect_residency, reprice, tier_for

from .test_conversation import ASK, STUDENT

ONLINE = "need a humanities credit for UT, fully online, cheapest"


@pytest.mark.parametrize(
    "text,value",
    [
        ("out of district", "out"),
        ("I'm out-of-district", "out"),
        ("out of state", "state"),
        ("in district", "in"),
        ("I live in Austin", "home:acc"),
        ("i live in plano", "home:collin"),
        ("live in the woodlands", "home:lonestar"),
        ("I live in dallas", "home:dallas"),
        ("i live in El Paso", None),
        ("humanities online", None),
    ],
)
def test_detect_residency(text, value):
    assert detect_residency(text.lower()) == value


def test_tiers():
    assert tier_for("", "acc") == "in_district"
    assert tier_for("home:acc", "acc") == "in_district"
    assert tier_for("home:acc", "collin") == "out_of_district"
    assert tier_for("state", "acc") == "out_of_state"


def test_reprice_uses_sample_rates_and_keeps_unpriced_options():
    o = Option(college_key="collin", college_name="Collin College", course="ENGL 2322", title="t", ut_course="E 316L",
               term="Spring 2027", crn="1", seats_open=3, price_usd=189, class_search_url="x", ate_source_url="y")  # fmt: skip
    rates = get_college("collin").tuition_per_credit
    out = reprice(o, "out")
    assert out.price_usd == 189 + 3 * (rates["out_of_district"] - rates["in_district"])
    assert out.base_price_usd == 189 and out.price_tier == "out_of_district"
    assert reprice(out, "in").price_usd == 189  # always re-priced from the base, never compounding
    unpriced = o.model_copy(update={"price_usd": None, "crn": None})
    assert reprice(unpriced, "out").price_usd is None  # never invent a price


def test_question_asked_once_before_reply_line(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    listing = svc.messenger.messages_for(STUDENT)[-1]
    assert RESIDENCY_ASK in listing and listing.rstrip().endswith("Reply 1-3")
    svc.bot.handle_inbound(STUDENT, STUDENT, "need gov online")
    assert RESIDENCY_ASK not in svc.messenger.messages_for(STUDENT)[-1]


def test_no_question_for_schools_without_prices(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "humanities credit at Santa Monica College")
    assert RESIDENCY_ASK not in svc.messenger.messages_for(STUDENT)[-1]


def test_answer_reprices_and_reranks_open_list(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, ONLINE)
    assert "1) ENGL 2322 British Literature I @ Collin College: $189" in svc.messenger.messages_for(STUDENT)[-1]
    svc.bot.handle_inbound(STUDENT, STUDENT, "I live in Austin")
    ack, listing = svc.messenger.messages_for(STUDENT)[-2:]
    assert ack.startswith("Got it: pricing you as in-district at Austin Community College")
    assert listing.splitlines()[2].startswith("1) ENGL 2322 British Literature I @ Austin Community College: $213")
    assert "out-of-district" in listing


def test_residency_in_the_same_text_as_the_ask(today, svc):
    intent = RuleBasedParser().parse("humanities online, out of state", today)
    assert intent.kind == "find" and intent.residency == "state"
    svc.bot.handle_inbound(STUDENT, STUDENT, "humanities online at collin, out of state")
    listing = svc.messenger.messages_for(STUDENT)[-1]
    assert "out-of-state" in listing and RESIDENCY_ASK not in listing


def test_answer_reprices_existing_plan(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "1")
    before = svc.store.get_plan("plan-1").requirements[0].chosen.price_usd
    svc.bot.handle_inbound(STUDENT, STUDENT, "out of district")
    plan = svc.store.get_plan("plan-1")
    assert plan.requirements[0].chosen.price_usd > before
    assert plan.requirements[0].chosen.price_tier == "out_of_district"
    assert all(a.price_tier == "out_of_district" for a in plan.requirements[0].alternatives if a.price_usd)
    assert svc.messenger.messages_for(STUDENT)[-1] == "Your plan's prices are updated too."
