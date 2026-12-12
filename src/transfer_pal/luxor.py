"""Luxor power-up (adapter only, not wired yet): a browser that runs in a Luxor sandbox.

Two jobs need a real browser:
  * POSTing UT's ATE (transfer equivalency) form and reading the result page.
  * Rendering a college's class schedule. Dallas College returns 403 to a plain fetch.

`LuxorBrowser` is the interface the rest of the app uses. `MockLuxorBrowser` serves pages built from
the local fixtures (the JSON is embedded in the page, so the adapters exercise the same parse path).
`LuxorSandboxBrowser` is where the real integration goes. It makes no network calls today: no
Luxor API has been called from this repo, and earlier placeholder endpoints were removed because
they were guesses. See docs/POWERUP_PROOF_PLAN.md for the minimal real integration.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from .catalog import colleges, load_json

SCHEDULE_EMBED_ID = "transfer-pal-schedule"
ATE_EMBED_ID = "transfer-pal-ate"


@dataclass
class BrowserPage:
    url: str
    status: int
    html: str


class LuxorBrowser(Protocol):
    def render(self, url: str) -> BrowserPage:
        """Load a URL in the sandbox browser and return the rendered DOM."""
        ...

    def post_form(self, url: str, fields: dict[str, str]) -> BrowserPage:
        """Open a page, fill a form with `fields`, submit it and return the result page."""
        ...


def embed_json(element_id: str, data: Any) -> str:
    payload = html_lib.escape(json.dumps(data), quote=False)
    return (
        f'<html><body><script type="application/json" id="{element_id}">{payload}</script>'
        "</body></html>"
    )


def extract_embedded_json(page: BrowserPage, element_id: str) -> Any | None:
    m = re.search(
        rf'<script type="application/json" id="{re.escape(element_id)}">(.*?)</script>',
        page.html,
        re.DOTALL,
    )
    return json.loads(html_lib.unescape(m.group(1))) if m else None


@dataclass
class MockLuxorBrowser:
    """Offline stand-in that renders fixture data as pages. Records every call."""

    calls: list[tuple[str, str]] = field(default_factory=list)

    def render(self, url: str) -> BrowserPage:
        self.calls.append(("render", url))
        for college in colleges().values():
            if college.live_schedule and college.class_search_url == url:
                data = load_json("schedules", f"{college.key}.json")
                return BrowserPage(url=url, status=200, html=embed_json(SCHEDULE_EMBED_ID, data))
        return BrowserPage(url=url, status=404, html="<html><body>not found</body></html>")

    def post_form(self, url: str, fields: dict[str, str]) -> BrowserPage:
        self.calls.append(("post_form", url))
        key = fields.get("institution_key", "")
        if key in colleges():
            data = load_json("ate", f"{key}.json")
            return BrowserPage(url=url, status=200, html=embed_json(ATE_EMBED_ID, data))
        return BrowserPage(url=url, status=200, html="<html><body>No institution found</body></html>")


class LuxorNotConnected(RuntimeError):
    """The real Luxor integration isn't wired yet, so no sandbox ran."""


class LuxorSandboxBrowser:
    """Real Luxor integration point (power-up). NOT WIRED: every call raises LuxorNotConnected.

    What a real version needs (details in docs/POWERUP_PROOF_PLAN.md):
      1. Steven signs in to Luxor, adds billing and creates an API key (LUXOR_API_KEY).
      2. Use Luxor's official SDK or documented API to create a sandbox, run a small script in it
         that loads the URL in a headless browser and prints the rendered HTML, then destroy it.
      3. Return BrowserPage(url, status, html) and record the sandbox id + run time so the plan
         page can show proof ("fetched via Luxor sandbox <id> at <time>").
    Until then real mode fails honestly: ATE and schedule lookups report "unavailable".
    """

    def __init__(self, api_key: str = "") -> None:
        self._configured = bool(api_key)  # the key itself is never stored in logs or reprs

    def _not_connected(self, what: str) -> LuxorNotConnected:
        # TODO(real): replace with a Luxor sandbox run via the official SDK (see class docstring).
        hint = "" if self._configured else " (LUXOR_API_KEY is not set either)"
        return LuxorNotConnected(f"Luxor sandbox browser is not wired yet; can't {what}{hint}")

    def render(self, url: str) -> BrowserPage:
        raise self._not_connected("render a page")

    def post_form(self, url: str, fields: dict[str, str]) -> BrowserPage:
        # TODO(real): map `fields` onto ATE's real form inputs (institution search, then course
        # list) inside the sandbox script.
        raise self._not_connected("submit the ATE form")
