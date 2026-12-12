"""Public pages: landing, health, sample plan, friendly 404."""

from __future__ import annotations

from fastapi.testclient import TestClient

from transfer_pal.app import create_app
from transfer_pal.web import build_sample_plan

from .conftest import make_services


def _client(**overrides) -> TestClient:
    return TestClient(create_app(make_services(**overrides)))


def test_landing_page_explains_and_is_honest():
    r = _client().get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    page = r.text
    assert "Transfer Pal" in page and "cheapest class" in page
    assert "Sample data" in page and "None of it is a real UT Austin" in " ".join(page.split())
    assert "Privacy" in page and "/plan/sample" in page
    assert "does HIST 1301 at Lone Star count at UT?" in page
    # Mock mode never pretends a number is live.
    assert "isn't live yet" in page


def test_landing_shows_number_only_in_real_mode():
    from transfer_pal.config import Settings

    mock = _client(linq_from_number="+15125550000").get("/").text
    assert "+15125550000" not in mock
    from transfer_pal.web import render_landing

    real = render_landing(Settings(mode="real", linq_from_number="+15125550000"))
    assert "Text +15125550000" in real and "isn't live yet" not in real


def test_healthz():
    body = _client().get("/healthz").json()
    assert body["ok"] is True and body["mode"] == "mock" and body["version"]


def test_sample_plan_page_is_labeled_and_uses_fixtures():
    r = _client().get("/plan/sample")
    assert r.status_code == 200
    assert "SAMPLE DATA" in r.text and "not a real student" in r.text
    plan = build_sample_plan()
    assert len(plan.requirements) >= 2
    assert all(req.chosen and req.chosen.sample_data for req in plan.requirements)


def test_missing_plan_is_a_friendly_html_404():
    r = _client().get("/plan/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "isn't here" in r.text and "/plan/sample" in r.text


def test_docs_hidden_outside_mock_mode():
    from transfer_pal.app import create_app as ca

    assert _client().get("/docs").status_code == 200
    svc = make_services()
    object.__setattr__(svc.settings, "mode", "real")
    assert TestClient(ca(svc)).get("/docs").status_code == 404
