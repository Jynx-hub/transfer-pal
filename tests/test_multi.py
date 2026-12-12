"""Multi-requirement asks: "gov and history, online, cheapest" becomes one plan with several rows."""

from __future__ import annotations

import pytest

from transfer_pal.parsing import RuleBasedParser, detect_core_areas, is_confirm

from .test_conversation import STUDENT

MULTI = "gov and history, online, cheapest"


@pytest.mark.parametrize(
    "text,areas",
    [
        (MULTI, ["070", "060"]),
        ("u.s. history and political science", ["060", "070"]),
        ("need math, english comp and humanities", ["020", "010", "040"]),
        ("art history", ["050"]),  # one keyword, not art + history
        ("humanities", ["040"]),
    ],
)
def test_detect_core_areas_in_order(text, areas):
    assert detect_core_areas(text) == areas


def test_parser_sets_extra_areas(today):
    intent = RuleBasedParser().parse(MULTI, today)
    assert intent.kind == "find" and intent.ut_core_area == "070" and intent.extra_areas == ["060"]
    assert intent.modality == "online"
    assert RuleBasedParser().parse("GOV 310L and history", today).extra_areas == []  # a UT course wins


@pytest.mark.parametrize("text", ["all", "both", "yes", "Sounds good!", "lock them in", "add all of them"])
def test_confirm_phrases(text):
    assert is_confirm(text)


@pytest.mark.parametrize("text", ["all history", "yes but cheaper", "2"])
def test_not_confirm(text):
    assert not is_confirm(text)


def test_multi_ask_offers_cheapest_per_area(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, MULTI)
    reply = svc.messenger.messages_for(STUDENT)[-1]
    assert "1) American & Texas Government (070): GOVT 2305" in reply and "$189" in reply
    assert "2) U.S. History (060): HIST 1301" in reply
    assert reply.endswith('Reply "all" to add both to your plan, or 1-2 to see more choices for that one.')


def test_all_adds_every_row_to_one_plan(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, MULTI)
    svc.bot.handle_inbound(STUDENT, STUDENT, "all")
    confirm, link = svc.messenger.messages_for(STUDENT)[-2:]
    assert confirm.startswith("Added 2 to your plan: GOVT 2305") and "Still missing:" in confirm
    assert link.endswith("/plan/plan-1")
    plan = svc.store.get_plan("plan-1")
    assert [r.code for r in plan.requirements] == ["070", "060"]
    assert all(r.alternatives for r in plan.requirements)  # re-solve still has fallbacks


def test_number_drills_into_one_row_then_picks(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, MULTI)
    svc.bot.handle_inbound(STUDENT, STUDENT, "the second one")
    listing = svc.messenger.messages_for(STUDENT)[-1]
    assert "U.S. History (060)" in listing and "cheapest first" in listing
    svc.bot.handle_inbound(STUDENT, STUDENT, "2")
    plan = svc.store.get_plan("plan-1")
    assert len(plan.requirements) == 1 and plan.requirements[0].code == "060"


def test_bundle_help_and_out_of_range(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, MULTI)
    svc.bot.handle_inbound(STUDENT, STUDENT, "huh")
    assert svc.messenger.messages_for(STUDENT)[-1].startswith('Reply "all"')
    svc.bot.handle_inbound(STUDENT, STUDENT, "7")
    assert svc.messenger.messages_for(STUDENT)[-1].startswith('Reply "all"')


def test_area_with_nothing_open_is_reported_not_invented(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "need math and humanities online")
    reply = svc.messenger.messages_for(STUDENT)[-1]
    assert "Mathematics (020): nothing with open seats in my data" in reply
    assert "1) Humanities (040)" in reply and 'add it' in reply


def test_all_without_bundle_is_help(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "all")
    assert "Transfer Pal" in svc.messenger.messages_for(STUDENT)[-1]
