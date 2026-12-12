from __future__ import annotations

from transfer_pal.models import Option, Plan, PlanEvent, Requirement
from transfer_pal.plan import LocalPlanPage, ShelledPlanPage, coverage_summary, resolve


def opt(college, course, crn, price, core=("040",), seats=5):
    return Option(
        college_key=college, college_name=college.title(), course=course, title="Lit", ut_course="E 316L",
        ut_core=list(core), term="Spring 2027", modality="online", crn=crn, seats_open=seats,
        price_usd=price, class_search_url="https://example.edu/search", ate_source_url="https://ate.example/",
    )


def make_plan():
    chosen = opt("dallas", "ENGL 2327", "21002", 251)
    alts = [
        opt("dallas", "ENGL 2322", "21001", 237),
        opt("dallas", "ENGL 2332", "21004", 262),
        opt("acc", "ENGL 2322", "44101", 213),
    ]
    req = Requirement(code="040", kind="core", label="Humanities (040)", chosen=chosen, alternatives=alts)
    return Plan(id="p1", chat_id="c1", term="Spring 2027", modality="online", created_at="now", requirements=[req])


def test_section_filled_swaps_to_cheapest_valid_alternative():
    plan = make_plan()
    changes = resolve(plan, PlanEvent(type="section_filled", college_key="dallas", crn="21002"))
    assert len(changes) == 1
    assert changes[0].old.seats_open == 0
    assert plan.requirements[0].chosen.crn == "44101"
    assert plan.revision == 2
    assert "21002" in plan.history[-1]


def test_unrelated_event_changes_nothing():
    plan = make_plan()
    assert resolve(plan, PlanEvent(type="section_filled", college_key="acc", crn="00000")) == []
    assert plan.revision == 1


def test_filled_alternative_is_excluded_from_future_resolves():
    plan = make_plan()
    resolve(plan, PlanEvent(type="section_filled", college_key="acc", crn="44101"))  # an alternative fills
    assert plan.requirements[0].chosen.crn == "21002"  # chosen untouched
    resolve(plan, PlanEvent(type="section_filled", college_key="dallas", crn="21002"))
    assert plan.requirements[0].chosen.crn == "21001"  # skips the filled ACC section


def test_ate_no_equivalent_drops_every_section_of_that_course():
    plan = make_plan()
    plan.requirements[0].alternatives.append(opt("dallas", "ENGL 2327", "21099", 200))
    changes = resolve(plan, PlanEvent(type="ate_no_equivalent", college_key="dallas", course="ENGL 2327"))
    assert len(changes) == 1 and "no UT equivalent" in changes[0].reason
    chosen = plan.requirements[0].chosen
    assert chosen.course != "ENGL 2327" and chosen.crn == "44101"


def test_requirement_goes_unmet_when_nothing_is_left():
    plan = make_plan()
    plan.requirements[0].alternatives = []
    changes = resolve(plan, PlanEvent(type="section_filled", college_key="dallas", crn="21002"))
    assert changes[0].new is None
    assert plan.requirements[0].status == "unmet" and plan.requirements[0].chosen is None
    covered, missing = coverage_summary(plan)
    assert "Humanities (040)" in missing


def test_coverage_counts_two_course_areas_as_partial():
    plan = make_plan()
    plan.requirements[0].chosen = opt("acc", "HIST 1301", "1", 100, core=("060",))
    covered, missing = coverage_summary(plan)
    assert "U.S. History (060) 1/2" in missing
    assert covered == []


def test_shelled_page_renders_and_escapes():
    page = ShelledPlanPage(LocalPlanPage("http://localhost:8000"))
    plan = make_plan()
    plan.history.append("<script>alert(1)</script>")
    assert page.publish(plan) == "http://localhost:8000/plan/p1"
    html = page.render_html(plan)
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "SAMPLE DATA" in html and "Shelled" in html
    assert page.published == [("p1", 1)]


def test_coverage_counts_distinct_ut_courses():
    plan = make_plan()
    plan.requirements[0].chosen = opt("acc", "HIST 1301", "1", 100, core=("060",))
    twin = plan.requirements[0].model_copy(update={"chosen": opt("dallas", "HIST 1301", "2", 90, core=("060",))})
    plan.requirements.append(twin)
    assert "U.S. History (060) 1/2" in coverage_summary(plan)[1]  # same UT course twice
    plan.requirements[1].chosen = plan.requirements[1].chosen.model_copy(update={"ut_course": "HIS 315L"})
    assert "U.S. History (060)" in coverage_summary(plan)[0]


def test_mock_plan_page_does_not_claim_shelled_powered_it():
    # B5: the mock page said "powered by Shelled" although Shelled was never called.
    plan = make_plan()
    mock_html = ShelledPlanPage(LocalPlanPage("http://x")).render_html(plan)
    assert "powered by Shelled" not in mock_html and "not published to Shelled" in mock_html
    real_html = ShelledPlanPage(LocalPlanPage("http://x"), mock=False).render_html(plan)
    assert "powered by Shelled" in real_html
