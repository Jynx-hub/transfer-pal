"""Live schedule adapters (sections, seats, price) for the 4 demo colleges.

Texas colleges share Texas Common Course Numbering (TCCN), so ENGL 2322 is the same course at
Dallas College, ACC, Collin and Lone Star. Matching is by TCCN course code.

Colleges without an adapter get the UT-equivalent course plus a link to their class search;
we never invent availability or price for them.
"""

from __future__ import annotations

from typing import Protocol

from .catalog import get_college, live_colleges, load_json
from .luxor import SCHEDULE_EMBED_ID, LuxorBrowser, LuxorNotConnected, extract_embedded_json
from .models import Section


class ScheduleUnavailable(RuntimeError):
    pass


class ScheduleAdapter(Protocol):
    college_key: str

    def sections(self, term: str) -> list[Section]: ...


def _to_sections(college_key: str, data: dict, term: str) -> list[Section]:
    return [
        Section(college_key=college_key, **row)
        for row in data["sections"]
        if row["term"].lower() == term.lower()
    ]


class FixtureScheduleAdapter:
    """Reads data/schedules/<college>.json (SAMPLE DATA)."""

    def __init__(self, college_key: str) -> None:
        self.college_key = college_key

    def sections(self, term: str) -> list[Section]:
        return _to_sections(self.college_key, load_json("schedules", f"{self.college_key}.json"), term)


class LuxorScheduleAdapter:
    """Renders the college's schedule page through a LuxorBrowser, then parses it. In mock mode
    that's MockLuxorBrowser serving fixtures; the real Luxor browser isn't wired yet."""

    def __init__(self, college_key: str, browser: LuxorBrowser, url: str) -> None:
        self.college_key = college_key
        self._browser = browser
        self._url = url

    def sections(self, term: str) -> list[Section]:
        try:
            page = self._browser.render(self._url)
        except LuxorNotConnected as exc:
            raise ScheduleUnavailable(str(exc)) from exc
        if page.status != 200:
            raise ScheduleUnavailable(f"{self.college_key} schedule returned HTTP {page.status}")
        data = extract_embedded_json(page, SCHEDULE_EMBED_ID)
        if data is None:
            # TODO(real): per-college HTML parsers (Dallas College first) producing the same
            # {"sections": [...]} shape as the fixtures.
            raise ScheduleUnavailable(f"real {self.college_key} schedule parsing not implemented")
        return _to_sections(self.college_key, data, term)


def build_schedule_adapters(browser: LuxorBrowser, all_via_luxor: bool = False) -> dict[str, ScheduleAdapter]:
    """Mock mode: Dallas College goes through the (mock) Luxor browser because the real site
    403s plain fetches; the others read fixtures. Real mode: everything goes through Luxor."""
    adapters: dict[str, ScheduleAdapter] = {}
    for college in live_colleges():
        if all_via_luxor or college.schedule_via == "luxor":
            adapters[college.key] = LuxorScheduleAdapter(college.key, browser, college.class_search_url)
        else:
            adapters[college.key] = FixtureScheduleAdapter(college.key)
    return adapters


def class_search_url(college_key: str) -> str:
    college = get_college(college_key)
    return college.class_search_url if college else ""
