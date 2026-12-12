"""Luxor power-up: a sandbox browser for pages that block plain HTTP fetches.

Two jobs need a real browser:
  * POSTing UT's ATE (transfer equivalency) form and reading the result page.
  * Rendering a college's class schedule. Dallas College returns 403 to a plain fetch.

`LuxorBrowser` is the interface. `MockLuxorBrowser` serves pages built from the local fixtures
(the JSON is embedded in the page, so the adapters exercise the same parse path).
`LuxorSandboxBrowser` is the real integration point; see the TODO(real) markers.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .catalog import colleges, load_json

log = logging.getLogger(__name__)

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


class LuxorSandboxBrowser:
    """Real Luxor sandbox browser client (power-up).

    Config: LUXOR_API_BASE, LUXOR_API_KEY.
    TODO(real): the session/goto/content endpoint names below are placeholders. Replace them with
    Luxor's documented API once Steven signs in and creates a key. The key is only ever sent in
    the Authorization header and never logged.
    """

    def __init__(self, api_base: str, api_key: str, client: httpx.Client | None = None) -> None:
        if not (api_base and api_key):
            raise ValueError("LuxorSandboxBrowser needs LUXOR_API_BASE and LUXOR_API_KEY")
        self._base = api_base.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._client = client or httpx.Client(timeout=60.0)

    def _session(self) -> str:
        # TODO(real): POST /sessions -> {"id": ...}
        resp = self._client.post(f"{self._base}/sessions", headers=self._headers, json={})
        resp.raise_for_status()
        return str(resp.json()["id"])

    def _close(self, session_id: str) -> None:
        # TODO(real): DELETE /sessions/{id}
        try:
            self._client.delete(f"{self._base}/sessions/{session_id}", headers=self._headers)
        except httpx.HTTPError:
            log.warning("luxor session close failed")

    def _goto_and_read(self, session_id: str, url: str, script: str | None = None) -> BrowserPage:
        # TODO(real): POST /sessions/{id}/goto, optional /evaluate, then GET /content
        base = f"{self._base}/sessions/{session_id}"
        resp = self._client.post(f"{base}/goto", headers=self._headers, json={"url": url})
        resp.raise_for_status()
        status = int(resp.json().get("status", 200))
        if script:
            self._client.post(
                f"{base}/evaluate", headers=self._headers, json={"script": script}
            ).raise_for_status()
        content = self._client.get(f"{base}/content", headers=self._headers)
        content.raise_for_status()
        return BrowserPage(url=url, status=status, html=content.text)

    def render(self, url: str) -> BrowserPage:
        session_id = self._session()
        try:
            return self._goto_and_read(session_id, url)
        finally:
            self._close(session_id)

    def post_form(self, url: str, fields: dict[str, str]) -> BrowserPage:
        # TODO(real): map `fields` onto ATE's real form inputs (institution search, then
        # course list). The selectors below are placeholders.
        assignments = ";".join(
            f"document.querySelector('[name={json.dumps(k)}]')?.setAttribute('value', {json.dumps(v)})"
            for k, v in fields.items()
        )
        script = f"{assignments};document.querySelector('form')?.submit();"
        session_id = self._session()
        try:
            return self._goto_and_read(session_id, url, script=script)
        finally:
            self._close(session_id)
