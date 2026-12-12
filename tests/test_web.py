"""Public pages: landing, health, sample plan, friendly 404."""

from __future__ import annotations

from urllib.parse import quote

from fastapi.testclient import TestClient

from transfer_pal.app import create_app
from transfer_pal.ui import FOOTER
from transfer_pal.web import EXAMPLES, build_sample_plan

from .conftest import make_services


def _client(**overrides) -> TestClient:
    return TestClient(create_app(make_services(**overrides)))


def test_landing_page_explains_and_is_honest():
    r = _client().get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    page = r.text
    flat = " ".join(page.split())
    assert "<h1>Text one number, get your transfer plan</h1>" in page and "Merry Shipmas" in page
    assert "Sample data" in page and "not real UT equivalencies" in flat and "confirm in ATE" in flat
    assert "/plan/sample" in page and "never show your name or number" in flat
    assert "not affiliated with UT Austin" in flat
    assert "does HIST 1301 at Lone Star count at UT?" in page
    assert f"<p>{FOOTER}</p>" in page
    assert "Mode:" not in page  # internal mode isn't advertised
    for tag in ("<title>", 'name="description"', 'name="theme-color"', 'property="og:title"', 'rel="icon"'):
        assert tag in page
    # Mock mode never pretends a number is live.
    assert "isn't live yet" in page and "Number not live yet" in page and "sms:" not in page


def test_landing_has_three_steps_and_example_conversation():
    page = _client().get("/").text
    assert "How it works" in page and page.count('<span class="n">') == 3
    for step in ("Text what you need", "Get 3 cheapest options", "Reply 1, 2 or 3"):
        assert step in page
    assert 'class="b me"' in page and 'class="b pal"' in page
    assert "$237" in page and "$251" in page and "$262" in page and ">2</div>" in page
    assert '<a href="/plan/sample">See your plan</a>' in page


def test_landing_shows_number_only_in_real_mode():
    from transfer_pal.config import Settings

    mock = _client(linq_from_number="+15125550000").get("/").text
    assert "+15125550000" not in mock and "(512) 555-0000" not in mock
    from transfer_pal.web import render_landing

    real = render_landing(Settings(mode="real", linq_from_number="+19496787142"))
    body = quote(EXAMPLES[0], safe="")
    assert f'href="sms:+19496787142&amp;body={body}"' in real
    assert "(949) 678-7142" in real and "Text it now" in real and "Copy the text" in real
    assert "On a computer? Text it from your phone." in real and "?body=" in real  # Android switch
    assert "isn't live yet" not in real


def test_favicon_and_unknown_pages():
    c = _client()
    assert c.get("/favicon.ico").status_code == 204
    r = c.get("/no-such-page")
    assert r.status_code == 404 and r.headers["content-type"].startswith("text/html") and FOOTER in r.text
    # API paths keep JSON 404s.
    api = c.get("/dev/nope")
    assert api.status_code == 404 and api.headers["content-type"].startswith("application/json")
    assert c.get("/webhooks/linq").status_code == 405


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
    assert "isn't here" in r.text and "/plan/sample" in r.text and "mistyped" in r.text
    assert 'href="/"' in r.text and FOOTER in r.text


def test_docs_hidden_outside_mock_mode():
    from transfer_pal.app import create_app as ca

    assert _client().get("/docs").status_code == 200
    svc = make_services()
    object.__setattr__(svc.settings, "mode", "real")
    assert TestClient(ca(svc)).get("/docs").status_code == 404
