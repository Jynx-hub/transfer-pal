"""Plan page polish: progress bar, share button, one card per class, next steps, honest labels."""

from __future__ import annotations

from transfer_pal.models import Option, Plan, Requirement
from transfer_pal.plan import render_plan_html
from transfer_pal.ui import FOOTER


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


def test_share_button_and_mobile_cards():
    page = render_plan_html(_plan(requirements=[Requirement(code="070", kind="core", label="Gov", chosen=_opt())]))
    assert '<button id="copy"' in page and "navigator.share" in page and "navigator.clipboard" in page
    assert "'Copy failed: ' + url" in page  # fallback shows the link to copy by hand
    assert page.count('class="card cls"') == 1 and "<table>" not in page  # one card per class, no table
    assert 'name="viewport"' in page and 'name="robots" content="noindex"' in page
    assert FOOTER in page and "Plan v1" in page and "revision" not in page


def test_class_card_shows_credit_cost_facts_and_next_steps():
    page = render_plan_html(_plan(requirements=[Requirement(code="070", kind="core", label="Gov", chosen=_opt())]))
    assert "GOVT 2305" in page and "Federal Government" in page and "Collin College" in page
    assert "Fills UT credit" in page and "GOV 310L" in page and "American &amp; Texas Government (070)" in page
    assert "Online" in page and "30 seats open" in page and "CRN 70103" in page
    assert "Next steps" in page and "UT's ATE</a>" in page and "with CRN <strong>70103</strong>" in page
    assert "I took GOVT 2305 at Collin College" in page
    assert "<b>1</b><span>class</span>" in page and "<b>$189</b>" in page


def test_sms_button_only_with_a_contact_number():
    plan = _plan(requirements=[Requirement(code="070", kind="core", label="Gov", chosen=_opt())])
    assert "sms:" not in render_plan_html(plan)
    page = render_plan_html(plan, contact_number="+19496787142")
    assert 'href="sms:+19496787142"' in page and "Text Transfer Pal to add a class" in page


def test_total_is_honest_about_unknown_prices_and_unmet_rows():
    plan = _plan(requirements=[
        Requirement(code="070", kind="core", label="Gov", chosen=_opt()),
        Requirement(code="060", kind="core", label="History", chosen=_opt(price_usd=None, crn=None)),
        Requirement(code="040", kind="core", label="Hum", status="unmet"),
    ])  # fmt: skip
    page = render_plan_html(plan)
    assert "$189 + 1 unpriced" in page and "Price not listed" in page
    assert "No option left, text me for another" in page


def test_prices_labeled_with_tier_and_sample_rate():
    o = _opt(price_usd=339, base_price_usd=189, price_tier="out_of_district")
    page = render_plan_html(_plan(requirements=[Requirement(code="070", kind="core", label="Gov", chosen=o)]))
    assert "$339<small>out-of-district, sample rate</small>" in page
    assert "SAMPLE DATA." in page


def test_empty_plan_says_what_to_do():
    page = render_plan_html(_plan(completed_areas={"060": 2}))
    assert "No classes picked yet" in page and "<table>" not in page


def test_non_http_links_are_inert():
    o = _opt(ate_source_url="javascript:alert(1)", class_search_url="JAVASCRIPT:alert(2)")
    page = render_plan_html(_plan(requirements=[Requirement(code="070", kind="core", label="Gov", chosen=o)]))
    assert "javascript:" not in page.lower().replace("navigator", "")
    assert 'href="#"' in page
