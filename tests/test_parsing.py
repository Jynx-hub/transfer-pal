from __future__ import annotations

import json
from datetime import date

import httpx
import pytest

from transfer_pal.parsing import OpenAICompatibleParser, RuleBasedParser, parse_term

P = RuleBasedParser()


def test_spec_example(today):
    i = P.parse("need a humanities credit for UT, fully online at Dallas College this spring, cheapest", today)
    assert i.kind == "find"
    assert i.ut_core_area == "040"
    assert i.ut_course is None
    assert i.college == "dallas"
    assert i.college_name == "Dallas College"
    assert i.term == "Spring 2027"
    assert i.modality == "online"
    assert i.sort_by == "price"


def test_college_is_optional(today):
    i = P.parse("cheapest online gov class for UT", today)
    assert i.kind == "find" and i.ut_core_area == "070" and i.college is None


def test_specific_ut_course_beats_keywords(today):
    i = P.parse("I need GOV 310L in person at ACC this summer", today)
    assert i.ut_course == "GOV 310L"
    assert i.ut_core_area is None
    assert i.college == "acc"
    assert i.modality == "in_person"
    assert i.term == "Summer 2027"


@pytest.mark.parametrize(
    "text,area",
    [
        ("need my US history credit", "060"),
        ("english comp please", "010"),
        ("a math class", "020"),
        ("psychology credit", "080"),
        ("fine arts requirement", "050"),
        ("lab science", "030"),
        ("core 040", "040"),
    ],
)
def test_core_area_keywords(today, text, area):
    assert P.parse(text, today).ut_core_area == area


def test_counts_question(today):
    i = P.parse("does HIST 1301 at Lone Star count at UT?", today)
    assert i.kind == "counts" and i.course == "HIST 1301" and i.college == "lonestar"


def test_choice_and_help_and_status(today):
    assert P.parse("2", today).kind == "choose"
    assert P.parse(" 3 ", today).choice == 3
    assert P.parse("hi", today).kind == "help"
    assert P.parse("what's left?", today).kind == "status"


def test_unknown_college_kept_by_name(today):
    i = P.parse("humanities online at Foothill College", today)
    assert i.college is None and i.college_name == "Foothill College"


def test_terms():
    assert parse_term("this spring", date(2026, 12, 12)) == "Spring 2027"
    assert parse_term("this spring", date(2027, 2, 1)) == "Spring 2027"
    assert parse_term("fall 2028", date(2026, 12, 12)) == "Fall 2028"
    assert parse_term("anything", date(2026, 12, 12)) == "Spring 2027"
    assert parse_term("anything", date(2027, 3, 1)) == "Summer 2027"


# --- OpenAI-compatible adapter (no network: httpx.MockTransport, fake key) -------------------


def _llm(handler) -> OpenAICompatibleParser:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatibleParser("https://llm.invalid/v1", "fake-key-for-tests", "any-model", client=client)


def test_llm_parser_merges_valid_fields(today):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        content = json.dumps({"kind": "find", "ut_core_area": "040", "college": "collin", "modality": "online",
                              "term": "Summer 2027"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    i = _llm(handler).parse("something humanities-ish at collin, online, summer", today)
    assert i.ut_core_area == "040" and i.college == "collin" and i.term == "Summer 2027"
    assert seen["auth"] == "Bearer fake-key-for-tests"
    assert seen["body"]["model"] == "any-model"
    assert "temperature" not in seen["body"]


def test_llm_parser_falls_back_on_error(today):
    i = _llm(lambda r: httpx.Response(500)).parse("need a humanities credit online", today)
    assert i.kind == "find" and i.ut_core_area == "040" and i.modality == "online"


def test_llm_parser_ignores_invalid_values(today):
    def handler(request):
        content = json.dumps({"kind": "find", "ut_core_area": "999", "college": "hogwarts", "modality": "telepathy"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    i = _llm(handler).parse("gov class at ACC online", today)
    assert i.ut_core_area == "070" and i.college == "acc" and i.modality == "online"
