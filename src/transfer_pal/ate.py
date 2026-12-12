"""UT transfer-equivalency lookups ("Counts at UT?").

The bot only repeats what ATE says, always with a source link, and never invents an
equivalency. The shipped fixtures are SAMPLE DATA, not real UT equivalencies.
"""

from __future__ import annotations

import json
import time
from typing import Callable, Protocol

from .catalog import DATA_DIR, get_college, load_json
from .luxor import ATE_EMBED_ID, LuxorBrowser, LuxorNotConnected, extract_embedded_json
from .models import Equivalency


class UnknownInstitution(LookupError):
    pass


class AteUnavailable(RuntimeError):
    pass


class AteAdapter(Protocol):
    source_url: str

    def lookup(self, college_key: str) -> list[Equivalency]:
        """Every ATE row for one sending institution."""
        ...


def _rows_to_equivalencies(data: dict, source_url: str) -> list[Equivalency]:
    sample = bool(data.get("SAMPLE_DATA", False))
    return [
        Equivalency(
            institution_key=data["institution_key"],
            institution=data["institution"],
            source_url=source_url,
            sample_data=sample,
            **row,
        )
        for row in data["equivalencies"]
    ]


class FixtureAteAdapter:
    """Reads cached ATE results from data/ate/<college>.json (SAMPLE DATA)."""

    def __init__(self, source_url: str) -> None:
        self.source_url = source_url

    def lookup(self, college_key: str) -> list[Equivalency]:
        if not DATA_DIR.joinpath("ate", f"{college_key}.json").exists():
            raise UnknownInstitution(college_key)
        return _rows_to_equivalencies(load_json("ate", f"{college_key}.json"), self.source_url)


class LuxorAteAdapter:
    """Looks up ATE by driving the ATE form in a browser. In mock mode the browser is
    MockLuxorBrowser; the real Luxor browser isn't wired yet (see luxor.py)."""

    def __init__(self, browser: LuxorBrowser, source_url: str) -> None:
        self._browser = browser
        self.source_url = source_url

    def lookup(self, college_key: str) -> list[Equivalency]:
        college = get_college(college_key)
        if college is None:
            raise UnknownInstitution(college_key)
        try:
            page = self._browser.post_form(
                self.source_url, {"institution_key": college.key, "institution": college.name}
            )
        except LuxorNotConnected as exc:
            raise AteUnavailable(str(exc)) from exc
        if page.status != 200:
            raise AteUnavailable(f"ATE returned HTTP {page.status}")
        data = extract_embedded_json(page, ATE_EMBED_ID)
        if data is None:
            # TODO(real): parse the real ATE results table into the same dict shape.
            raise AteUnavailable("real ATE page parsing is not implemented yet")
        return _rows_to_equivalencies(data, self.source_url)


class CachedAteAdapter:
    """Wraps any AteAdapter with a per-institution cache and a TTL.

    Repeat questions about the same college don't re-run the lookup (in real mode that's a browser
    session). Failures are never cached. With SqliteStore the cache survives restarts.
    """

    def __init__(
        self,
        inner: AteAdapter,
        store,
        ttl_seconds: float,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._inner = inner
        self._store = store
        self._ttl = ttl_seconds
        self._clock = clock
        self.hits = 0
        self.misses = 0

    @property
    def source_url(self) -> str:
        return self._inner.source_url

    def lookup(self, college_key: str) -> list[Equivalency]:
        key = f"ate:{college_key}"
        now = self._clock()
        cached = self._store.cache_get(key)
        if cached is not None and now - cached[0] < self._ttl:
            self.hits += 1
            return [Equivalency.model_validate(row) for row in json.loads(cached[1])]
        self.misses += 1
        rows = self._inner.lookup(college_key)
        self._store.cache_put(key, now, json.dumps([r.model_dump() for r in rows]))
        return rows


def counting_equivalencies(
    rows: list[Equivalency], core_area: str | None = None, ut_course: str | None = None
) -> list[Equivalency]:
    """Rows where ATE says the course is equivalent AND covers the requested area/course."""
    out = []
    for row in rows:
        if row.status != "equivalent" or not row.ut_course:
            continue
        if ut_course and row.ut_course != ut_course:
            continue
        if core_area and core_area not in row.ut_core:
            continue
        out.append(row)
    return out


def find_course(rows: list[Equivalency], course: str) -> Equivalency | None:
    target = course.replace(" ", "").upper()
    return next((r for r in rows if r.course.replace(" ", "").upper() == target), None)
