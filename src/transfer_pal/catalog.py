"""Static catalog data: colleges and UT core areas."""

from __future__ import annotations

import json
import re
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


def match_college(text: str) -> College | None:
    """Find a known college mentioned in free text (longest alias wins)."""
    lower = text.lower()
    pairs = sorted(
        ((alias, college) for college in colleges().values() for alias in college.aliases),
        key=lambda p: len(p[0]),
        reverse=True,
    )
    for alias, college in pairs:
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            return college
    return None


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
