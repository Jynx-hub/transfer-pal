from __future__ import annotations

from transfer_pal.ate import FixtureAteAdapter
from transfer_pal.config import DEFAULT_ATE_SOURCE_URL
from transfer_pal.luxor import MockLuxorBrowser
from transfer_pal.models import Intent, Option
from transfer_pal.ranking import sort_options, top_choices
from transfer_pal.schedules import build_schedule_adapters
from transfer_pal.search import find_options


def opt(college, course, crn, price, seats=10):
    return Option(
        college_key=college, college_name=college.title(), course=course, title="t", ut_course="X 1",
        term="Spring 2027", modality="online", crn=crn, seats_open=seats, price_usd=price,
        class_search_url="u", ate_source_url="a",
    )


def test_cheapest_first_then_seats():
    a, b, c = opt("a", "C1", "1", 200), opt("b", "C1", "2", 150), opt("c", "C1", "3", 150, seats=30)
    assert [o.crn for o in sort_options([a, b, c])] == ["3", "2", "1"]


def test_unpriced_options_sort_last():
    unpriced = opt("z", "C9", None, None)
    unpriced = unpriced.model_copy(update={"crn": None, "seats_open": None})
    assert sort_options([unpriced, opt("a", "C1", "1", 999)])[-1] is unpriced


def test_top_choices_dedupes_college_course():
    opts = [opt("a", "C1", "1", 100), opt("a", "C1", "2", 101), opt("b", "C1", "3", 120), opt("a", "C2", "4", 130)]
    assert [o.crn for o in top_choices(opts, 3)] == ["1", "3", "4"]


def _search(intent):
    browser = MockLuxorBrowser()
    return find_options(intent, FixtureAteAdapter(DEFAULT_ATE_SOURCE_URL), build_schedule_adapters(browser)), browser


def test_search_across_demo_colleges():
    res, browser = _search(Intent(kind="find", ut_core_area="040", term="Spring 2027", modality="online"))
    top = top_choices(sort_options(res.options), 3)
    assert [(o.college_key, o.course, o.price_usd) for o in top] == [
        ("collin", "ENGL 2322", 189),
        ("lonestar", "ENGL 2332", 198),
        ("acc", "ENGL 2322", 213),
    ]
    keys = {(o.college_key, o.course) for o in res.options}
    # ATE says no equivalent (sample) -> never offered
    assert ("lonestar", "ENGL 2327") not in keys
    assert not any(o.course == "HUMA 1301" for o in res.options)
    # counts at UT but not for core 040 -> not offered for a humanities ask
    assert not any(o.course == "PHIL 1301" for o in res.options)
    # full sections are never offered
    assert all(o.seats_open and o.seats_open > 0 for o in res.options)
    # Dallas College goes through the Luxor browser (its site 403s plain fetches)
    assert browser.calls and browser.calls[0][0] == "render"


def test_modality_filter():
    res, _ = _search(Intent(kind="find", ut_core_area="040", term="Spring 2027", modality="in_person"))
    assert res.options and all(o.modality == "in_person" for o in res.options)


def test_out_of_state_college_never_gets_invented_price():
    res, _ = _search(Intent(kind="find", ut_core_area="040", college="smc", college_name="Santa Monica College",
                            term="Spring 2027"))
    assert len(res.options) == 1
    o = res.options[0]
    assert o.course == "ENGL 6" and o.ut_course == "E 316M"
    assert o.price_usd is None and o.seats_open is None and o.crn is None
    assert o.class_search_url.startswith("https://")
    assert [c.key for c in res.no_live_schedule] == ["smc"]


def test_wrong_term_returns_nothing():
    res, _ = _search(Intent(kind="find", ut_core_area="040", term="Fall 2031"))
    assert res.options == []
