"""Typo tolerance in the rule parser (review gap G4)."""

from __future__ import annotations

import pytest

from transfer_pal.catalog import match_college
from transfer_pal.parsing import RuleBasedParser

from .conftest import make_services

P = RuleBasedParser()


@pytest.mark.parametrize(
    "text,area",
    [
        ("humanites credit", "040"),
        ("need a humanties class online", "040"),
        ("histroy online", "060"),
        ("need govt", "070"),
        ("goverment credit this summer", "070"),
        ("pyschology at acc", "080"),
        ("calclus online", "020"),
    ],
)
def test_typos_find_the_core_area(today, text, area):
    intent = P.parse(text, today)
    assert intent.kind == "find" and intent.ut_core_area == area


@pytest.mark.parametrize(
    "text,key",
    [
        ("humanities at dalas college", "dallas"),
        ("gov online at colin", "collin"),
        ("history at lonestar", "lonestar"),
        ("humanities at austin comunity college", "acc"),
    ],
)
def test_typos_find_the_college(text, key):
    college = match_college(text)
    assert college is not None and college.key == key


@pytest.mark.parametrize(
    "text",
    [
        "humanities at any community college",
        "humanities at Blinn College",
        "humanities at Austin College",
        "gov at Dallas Baptist University",
    ],
)
def test_fuzzy_college_does_not_overreach(text):
    assert match_college(text) is None


def test_common_words_are_not_typos(today):
    assert P.parse("still waiting on my advisor", today).kind == "help"
    assert P.parse("online", today).kind == "help"


def test_typo_end_to_end(svc):
    svc.bot.handle_inbound("+1", "+1", "need a humanites credit online at dalas college")
    reply = svc.messenger.messages_for("+1")[-1]
    assert "Humanities (040)" in reply and "Dallas College" in reply and "Reply 1-3" in reply


def test_help_lists_core_areas():
    svc = make_services()
    svc.bot.handle_inbound("+1", "+1", "I need a class")
    assert "US history" in svc.messenger.messages_for("+1")[-1]
