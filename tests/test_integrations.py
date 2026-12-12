"""Power-up integration points (Luxor adapter, plan tracker) and config hygiene. No network calls."""

from __future__ import annotations

import pytest

from transfer_pal.ate import AteUnavailable, LuxorAteAdapter, UnknownInstitution
from transfer_pal.config import Settings
from transfer_pal.linq import LinqAdapter, LinqSandboxGuard
from transfer_pal.luxor import BrowserPage, LuxorNotConnected, LuxorSandboxBrowser, MockLuxorBrowser
from transfer_pal.schedules import LuxorScheduleAdapter, ScheduleUnavailable
from transfer_pal.store import InMemoryStore

FAKE = "fake-key-for-tests"


def test_luxor_ate_adapter_with_mock_browser():
    browser = MockLuxorBrowser()
    ate = LuxorAteAdapter(browser, "https://ate.example/")
    rows = ate.lookup("collin")
    assert rows and all(r.sample_data for r in rows)
    assert browser.calls == [("post_form", "https://ate.example/")]
    with pytest.raises(UnknownInstitution):
        ate.lookup("hogwarts")


def test_luxor_adapters_refuse_unparsed_real_pages():
    class RealishBrowser:
        def render(self, url):
            return BrowserPage(url, 200, "<html><table>real schedule</table></html>")

        def post_form(self, url, fields):
            return BrowserPage(url, 200, "<html><table>real ATE</table></html>")

    with pytest.raises(AteUnavailable):
        LuxorAteAdapter(RealishBrowser(), "https://ate.example/").lookup("dallas")
    with pytest.raises(ScheduleUnavailable):
        LuxorScheduleAdapter("dallas", RealishBrowser(), "https://x").sections("Spring 2027")


def test_luxor_schedule_403_is_an_error():
    class Forbidden:
        def render(self, url):
            return BrowserPage(url, 403, "Forbidden")

    with pytest.raises(ScheduleUnavailable):
        LuxorScheduleAdapter("dallas", Forbidden(), "https://x").sections("Spring 2027")


def test_real_clients_need_config():
    with pytest.raises(ValueError):
        LinqAdapter(LinqSandboxGuard(InMemoryStore()), "", "", "")


def test_luxor_sandbox_browser_is_honestly_unwired():
    # No invented endpoints: the real browser makes no network calls and says it isn't wired.
    b = LuxorSandboxBrowser(FAKE)
    with pytest.raises(LuxorNotConnected, match="not wired"):
        b.render("https://www.dallascollege.edu/courses/")
    with pytest.raises(LuxorNotConnected):
        b.post_form("https://ate.example/", {"institution_key": "dallas"})
    assert FAKE not in repr(b) and FAKE not in str(vars(b))
    assert "LUXOR_API_KEY is not set" in str(LuxorSandboxBrowser()._not_connected("x"))


def test_unwired_luxor_surfaces_as_unavailable_not_a_crash():
    with pytest.raises(AteUnavailable):
        LuxorAteAdapter(LuxorSandboxBrowser(FAKE), "https://ate.example/").lookup("dallas")
    with pytest.raises(ScheduleUnavailable):
        LuxorScheduleAdapter("dallas", LuxorSandboxBrowser(FAKE), "https://x").sections("Spring 2027")


def test_no_invented_power_up_endpoints_or_config():
    from pathlib import Path

    src = Path(__file__).resolve().parent.parent / "src" / "transfer_pal"
    code = "\n".join(p.read_text() for p in src.rglob("*.py"))
    for invented in ("/sessions", "/goto", "/content", "SHELLED_API", "LUXOR_API_BASE", "_publish_to_shelled"):
        assert invented not in code, invented


def test_settings_repr_hides_secrets():
    s = Settings.from_env({"LLM_API_KEY": FAKE, "LUXOR_API_KEY": FAKE,
                           "LINQ_API_KEY": FAKE, "LINQ_WEBHOOK_SECRET": FAKE})
    assert FAKE not in repr(s)
    assert s.is_mock and not s.llm_configured
