"""Static catalog data: colleges and UT core areas."""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

DATA_DIR = Path(__file__).parent / "data"


def load_json(*parts: str) -> Any:
    return json.loads(DATA_DIR.joinpath(*parts).read_text())


class College(BaseModel):
    key: str
    name: str
    aliases: list[str]
    state: str
    live_schedule: bool
    schedule_via: str | None = None  # "luxor" | "fixture" | None
    class_search_url: str
    tuition_per_credit: dict[str, float] = {}  # SAMPLE DATA: in_district / out_of_district / out_of_state
    district_cities: list[str] = []  # SAMPLE DATA: cities treated as in-district


class CoreArea(BaseModel):
    code: str
    label: str
    required_courses: int
    keywords: list[str]

    @property
    def display(self) -> str:
        return f"{self.label} ({self.code})"


@lru_cache(maxsize=1)
def colleges() -> dict[str, College]:
    return {c["key"]: College(**c) for c in load_json("colleges.json")["colleges"]}


def get_college(key: str | None) -> College | None:
    return colleges().get(key) if key else None


def live_colleges() -> list[College]:
    return [c for c in colleges().values() if c.live_schedule]


FUZZY_CUTOFF = 0.84  # "dalas" ~ "dallas" (0.91), "histroy" ~ "history" (0.86); "college" !~ "collin"


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9&.']+", text.lower())


def _alias_pairs() -> list[tuple[str, College]]:
    return sorted(
        ((alias, college) for college in colleges().values() for alias in college.aliases),
        key=lambda p: len(p[0]),
        reverse=True,
    )


def match_college(text: str) -> College | None:
    """Find a known college mentioned in free text (longest alias wins), tolerating typos."""
    lower = text.lower()
    for alias, college in _alias_pairs():
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            return college
    return _fuzzy_college(words(text))


def _fuzzy_college(tokens: list[str]) -> College | None:
    """Typo match ("dalas college", "colin"). Every word of the alias must be close, words under 4
    letters must match exactly, and at least one alias word must be 5+ letters, so "any community
    college" never turns into "austin community college"."""
    best: tuple[float, College] | None = None
    for alias, college in _alias_pairs():
        parts = alias.split()
        if max(len(p) for p in parts) < 5:
            continue
        for i in range(len(tokens) - len(parts) + 1):
            window = tokens[i : i + len(parts)]
            scores = [
                (1.0 if w == p else 0.0) if min(len(w), len(p)) < 4 else similar(w, p)
                for w, p in zip(window, parts)
            ]
            if min(scores) >= FUZZY_CUTOFF:
                score = sum(scores) / len(scores)
                if best is None or score > best[0]:
                    best = (score, college)
    return best[1] if best else None


@lru_cache(maxsize=1)
def core_areas() -> dict[str, CoreArea]:
    return {a["code"]: CoreArea(**a) for a in load_json("ut_core.json")["areas"]}


def core_display(code: str) -> str:
    area = core_areas().get(code)
    return area.display if area else code


def ut_course_prefixes() -> set[str]:
    """UT department prefixes that appear in the ATE fixtures (e.g. GOV, HIS, E)."""
    prefixes: set[str] = set()
    for path in DATA_DIR.joinpath("ate").glob("*.json"):
        for row in json.loads(path.read_text())["equivalencies"]:
            if row.get("ut_course"):
                prefixes.add(row["ut_course"].split()[0])
    return prefixes


@lru_cache(maxsize=1)
def _ut_course_core_map() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for path in DATA_DIR.joinpath("ate").glob("*.json"):
        for row in json.loads(path.read_text())["equivalencies"]:
            if row.get("ut_course") and row.get("ut_core"):
                out.setdefault(row["ut_course"], row["ut_core"])
    return out


def ut_course_core(ut_course: str) -> list[str]:
    """UT core areas a UT course counts toward, from the ATE data (SAMPLE DATA in mock mode)."""
    return list(_ut_course_core_map().get(ut_course, []))
