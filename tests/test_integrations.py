"""Power-up integration points (Luxor, Shelled) and config hygiene. No network calls."""

from __future__ import annotations

import httpx
import pytest

from transfer_pal.ate import AteUnavailable, LuxorAteAdapter, UnknownInstitution
from transfer_pal.config import Settings
from transfer_pal.linq import LinqAdapter, LinqSandboxGuard
from transfer_pal.luxor import BrowserPage, LuxorSandboxBrowser, MockLuxorBrowser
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
        LuxorSandboxBrowser("", "")
    with pytest.raises(ValueError):
        LinqAdapter(LinqSandboxGuard(InMemoryStore()), "", "", "")


def test_luxor_sandbox_browser_sends_key_only_in_header():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/sessions") and request.method == "POST":
            return httpx.Response(200, json={"id": "s1"})
        if request.url.path.endswith("/goto"):
            return httpx.Response(200, json={"status": 200})
        if request.url.path.endswith("/content"):
            return httpx.Response(200, text="<html>ok</html>")
        return httpx.Response(200, json={})

    b = LuxorSandboxBrowser("https://luxor.invalid", FAKE, client=httpx.Client(transport=httpx.MockTransport(handler)))
    page = b.render("https://www.dallascollege.edu/courses/")
    assert page.status == 200 and page.html == "<html>ok</html>"
    assert all(r.headers["authorization"] == f"Bearer {FAKE}" for r in seen)
    assert all(FAKE not in str(r.url) and FAKE.encode() not in r.content for r in seen)


def test_settings_repr_hides_secrets():
    s = Settings.from_env({"LLM_API_KEY": FAKE, "LUXOR_API_KEY": FAKE, "SHELLED_API_KEY": FAKE,
                           "LINQ_API_KEY": FAKE, "LINQ_WEBHOOK_SECRET": FAKE})
    assert FAKE not in repr(s)
    assert s.is_mock and not s.llm_configured
