"""Number words and pick phrases (review gap G5) plus open-list and closed-list replies."""

from __future__ import annotations

import pytest

from transfer_pal.parsing import parse_choice

from .test_conversation import ASK, STUDENT


@pytest.mark.parametrize(
    "text,n",
    [
        ("2", 2), ("two", 2), ("Two!", 2), ("the second one", 2), ("2nd", 2), ("option 3", 3),
        ("#2 please", 2), ("I'll take number 1", 1), ("one", 1), ("option one", 1), ("ok 3", 3),
        ("the first", 1), ("0", 0), ("10", 10), ("the last one", -1), ("lets go with the third one", 3),
    ],
)  # fmt: skip
def test_parse_choice(text, n):
    assert parse_choice(text) == n


@pytest.mark.parametrize(
    "text",
    ["need 2 history classes", "humanities", "one more gov class online", "2 or 3", "yes", "", "12345"],
)
def test_not_a_pick(text):
    assert parse_choice(text) is None


@pytest.mark.parametrize("pick,crn", [("two", "21002"), ("the second one", "21002"), ("option 3", "21004"), ("the last one", "21004")])
def test_word_picks_lock_in(svc, pick, crn):
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, pick)
    assert svc.messenger.messages_for(STUDENT)[-2].startswith("Locked in #")
    assert svc.store.get_plan("plan-1").requirements[0].chosen.crn == crn


def test_unparsed_text_with_open_list_says_list_is_open(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "hmm idk")
    assert svc.messenger.messages_for(STUDENT)[-1] == "Reply 1-3 to pick from my list, or text a new request."
    svc.bot.handle_inbound(STUDENT, STUDENT, "two")  # list still open
    assert svc.messenger.messages_for(STUDENT)[-2].startswith("Locked in #2")


def test_double_pick_after_lock_in_is_explained(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "2")
    svc.bot.handle_inbound(STUDENT, STUDENT, "2")
    assert "already picked" in svc.messenger.messages_for(STUDENT)[-1]
    assert len(svc.store.get_plan("plan-1").requirements) == 1


def test_no_row_at_school_without_schedule_does_not_mention_seats(svc):
    # Review B11: "...with open seats..." implied a schedule we don't have for NOVA.
    svc.bot.handle_inbound(STUDENT, STUDENT, "need gov credit at nova")
    reply = svc.messenger.messages_for(STUDENT)[-1]
    assert "ATE has no row at Northern Virginia Community College" in reply
    assert "open seats" not in reply and "won't guess" in reply


def test_no_open_seats_at_live_college_keeps_seat_wording(svc):
    svc.bot.handle_inbound(STUDENT, STUDENT, "need visual and performing arts online at dallas college")
    assert "with open seats" in svc.messenger.messages_for(STUDENT)[-1]
