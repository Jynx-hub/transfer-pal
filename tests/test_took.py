""""I already took X / I have Y" feeds the core coverage tracker (self-reported, labeled so)."""

from __future__ import annotations

import pytest

from transfer_pal.models import Plan
from transfer_pal.parsing import RuleBasedParser
from transfer_pal.plan import coverage_summary

from .test_conversation import ASK, STUDENT

P = RuleBasedParser()


@pytest.mark.parametrize(
    "text,expect",
    [
        ("I already took gov", {"ut_core_area": "070", "took_count": None}),
        ("took one history class", {"ut_core_area": "060", "took_count": 1}),
        ("i have humanities done", {"ut_core_area": "040"}),
        ("already finished english comp and math", {"ut_core_area": "010", "extra_areas": ["020"]}),
        ("I took GOV 310L", {"ut_course": "GOV 310L"}),
        ("I already took HIST 1301 at ACC", {"course": "HIST 1301", "college": "acc"}),
        ("already took histroy", {"ut_core_area": "060"}),
    ],
)
def test_took_parsing(today, text, expect):
    intent = P.parse(text, today)
    assert intent.kind == "took"
    for k, v in expect.items():
        assert getattr(intent, k) == v, k


@pytest.mark.parametrize(
    "text,kind",
    [
        ("I have to take history online", "find"),
        ("I still need gov, already took history", "find"),
        ("does HIST 1301 at ACC count at UT?", "counts"),
        ("I already took it", "help"),
    ],
)
def test_not_took(today, text, kind):
    assert P.parse(text, today).kind == kind


def test_took_area_marks_done_and_says_self_reported(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "I already took gov")
    reply, link = svc.messenger.messages_for(STUDENT)[-2:]
    assert "you told me; I don't check transcripts" in reply
    assert "Covered: American & Texas Government (070)" in reply
    assert link.startswith("Plan: http")
    assert svc.store.get_plan("plan-1").completed_areas == {"070": 2}


def test_took_one_of_two(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "took one history class")
    reply = svc.messenger.messages_for(STUDENT)[-2]
    assert "(1 of 2 courses)" in reply and "U.S. History (060) 1/2" in reply


def test_took_college_course_goes_through_ate(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "I already took HIST 1301 at ACC")
    reply = svc.messenger.messages_for(STUDENT)[-2]
    assert "(= UT HIS 315K)" in reply and "U.S. History (060) 1/2" in reply
    assert svc.store.get_plan("plan-1").completed_courses == ["HIS 315K"]
    svc.bot.handle_inbound(STUDENT, STUDENT, "took ZZZ 1234 at acc")
    assert "didn't count it" in svc.messenger.messages_for(STUDENT)[-1]


def test_took_counts_with_planned_picks_in_one_plan(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "1")
    svc.bot.handle_inbound(STUDENT, STUDENT, "already took gov and history")
    plan = svc.store.get_plan("plan-1")
    covered, _ = coverage_summary(plan)
    assert {"Humanities (040)", "U.S. History (060)", "American & Texas Government (070)"} <= set(covered)


def test_took_keeps_open_list_open(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "I already took gov")
    svc.bot.handle_inbound(STUDENT, STUDENT, "2")
    assert svc.messenger.messages_for(STUDENT)[-2].startswith("Locked in #2")


def test_completed_course_and_same_planned_course_count_once():
    from transfer_pal.models import Option, Requirement

    o = Option(
        college_key="collin", college_name="Collin College", course="GOVT 2305", title="Federal Government",
        ut_course="GOV 310L", ut_core=["070"], term="Spring 2027", class_search_url="x", ate_source_url="y",
    )  # fmt: skip
    plan = Plan(id="p", chat_id="c", term="Spring 2027", modality="online", created_at="now",
                requirements=[Requirement(code="070", kind="core", label="Gov", chosen=o)],
                completed_courses=["GOV 310L"])  # fmt: skip
    _, missing = coverage_summary(plan)
    assert "American & Texas Government (070) 1/2" in missing
