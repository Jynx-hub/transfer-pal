"""Plan page polish: progress bar, copy-link button, mobile labels, honest labels."""

from __future__ import annotations

from transfer_pal.models import Option, Plan, Requirement
from transfer_pal.plan import render_plan_html


def _opt(**kw) -> Option:
    base = dict(
        college_key="collin", college_name="Collin College", course="GOVT 2305", title="Federal Government",
        ut_course="GOV 310L", ut_core=["070"], term="Spring 2027", modality="online", crn="70103",
        seats_open=30, price_usd=189, class_search_url="https://collin.example/", ate_source_url="https://ate.example/",
    )  # fmt: skip
    return Option(**{**base, **kw})


def _plan(**kw) -> Plan:
    return Plan(id="p", chat_id="c", term="Spring 2027", modality="online", created_at="now", **kw)


def test_progress_bar_counts_done_and_planned():
    plan = _plan(
        requirements=[Requirement(code="070", kind="core", label="Gov (070)", chosen=_opt())],
        completed_areas={"040": 1},
    )
    page = render_plan_html(plan)
    assert "1 of 8</strong> core areas covered" in page  # 040 covered; 070 is 1/2
    assert "2 of 10 core courses done or planned" in page
    assert 'class="done" style="width:10%"' in page and 'class="planned" style="width:10%"' in page
    assert "covered: 1 done (you said)" in page and "1/2: 1 planned" in page
    assert "It doesn't check transcripts" in page


def test_copy_link_button_and_mobile_labels():
    page = render_plan_html(_plan(requirements=[Requirement(code="070", kind="core", label="Gov", chosen=_opt())]))
    assert '<button id="copy"' in page and "navigator.clipboard" in page
    assert "data-label='Price'" in page and "@media (max-width:640px)" in page
    assert 'name="viewport"' in page


def test_prices_labeled_with_tier_and_sample_rate():
    o = _opt(price_usd=339, base_price_usd=189, price_tier="out_of_district")
    page = render_plan_html(_plan(requirements=[Requirement(code="070", kind="core", label="Gov", chosen=o)]))
    assert "$339<br><small>out-of-district, sample rate</small>" in page
    assert "SAMPLE DATA." in page


def test_empty_plan_says_what_to_do():
    page = render_plan_html(_plan(completed_areas={"060": 2}))
    assert "No classes picked yet" in page and "<table>" not in page


def test_non_http_links_are_inert():
    o = _opt(ate_source_url="javascript:alert(1)", class_search_url="JAVASCRIPT:alert(2)")
    page = render_plan_html(_plan(requirements=[Requirement(code="070", kind="core", label="Gov", chosen=o)]))
    assert "javascript:" not in page.lower().replace("navigator", "")
    assert 'href="#"' in page
