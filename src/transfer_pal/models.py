"""Shared data models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Modality = Literal["online", "in_person", "hybrid", "any"]
IntentKind = Literal["find", "counts", "choose", "confirm", "took", "residency", "status", "help"]

MODALITY_LABELS = {"online": "online", "in_person": "in person", "hybrid": "hybrid", "any": "any format"}


class Intent(BaseModel):
    """Structured version of a student's text."""

    kind: IntentKind = "find"
    ut_core_area: str | None = None  # e.g. "040"
    extra_areas: list[str] = Field(default_factory=list)  # "gov and history" -> 070 + ["060"]
    ut_course: str | None = None  # e.g. "GOV 310L"
    college: str | None = None  # college key when recognized, e.g. "dallas"
    college_name: str | None = None  # display / raw name (may be unknown to us)
    course: str | None = None  # a college's own course code, for "counts at UT?" questions
    term: str = ""  # e.g. "Spring 2027"
    modality: Modality = "any"
    sort_by: Literal["price"] = "price"
    choice: int | None = None
    took_count: int | None = None  # "I took one history class" -> 1 (else the whole area)
    residency: str | None = None  # see pricing.py: "in" | "out" | "state" | "home:<college>"


class Equivalency(BaseModel):
    institution_key: str
    institution: str
    course: str
    title: str
    ut_course: str | None = None
    ut_title: str | None = None
    ut_core: list[str] = Field(default_factory=list)
    status: Literal["equivalent", "no_equivalent"]
    note: str | None = None
    source_url: str
    sample_data: bool = True


class Section(BaseModel):
    college_key: str
    crn: str
    course: str
    title: str
    modality: str
    seats_open: int
    price_usd: float | None = None
    term: str


class Option(BaseModel):
    """One way to earn the requested UT credit."""

    college_key: str
    college_name: str
    course: str
    title: str
    ut_course: str
    ut_core: list[str] = Field(default_factory=list)
    term: str
    modality: str | None = None
    crn: str | None = None
    seats_open: int | None = None
    price_usd: float | None = None  # None means we have no live price; never invented
    base_price_usd: float | None = None  # in-district price the residency tiers start from
    price_tier: str | None = None  # "in_district" | "out_of_district" | "out_of_state"
    class_search_url: str
    ate_source_url: str
    sample_data: bool = True

    @property
    def key(self) -> str:
        return f"{self.college_key}:{self.course}:{self.crn or 'nolive'}"

    @property
    def has_live_data(self) -> bool:
        return self.crn is not None and self.price_usd is not None


class Requirement(BaseModel):
    code: str  # core area code ("040") or UT course ("GOV 310L")
    kind: Literal["core", "course"]
    label: str
    status: Literal["planned", "unmet"] = "planned"
    chosen: Option | None = None
    alternatives: list[Option] = Field(default_factory=list)
    excluded: list[str] = Field(default_factory=list)  # option keys ruled out by events


class Plan(BaseModel):
    id: str
    chat_id: str
    term: str
    modality: str
    created_at: str
    revision: int = 1
    requirements: list[Requirement] = Field(default_factory=list)
    history: list[str] = Field(default_factory=list)
    # What the student told us they already have. Self-reported, never verified.
    completed_courses: list[str] = Field(default_factory=list)  # UT courses, e.g. "GOV 310L"
    completed_areas: dict[str, int] = Field(default_factory=dict)  # core area -> courses done


class PlanEvent(BaseModel):
    type: Literal["section_filled", "ate_no_equivalent"]
    college_key: str
    crn: str | None = None
    course: str | None = None


class PlanChange(BaseModel):
    requirement: str
    reason: str
    old: Option
    new: Option | None = None


class ChatState(BaseModel):
    chat_id: str
    contact: str
    stage: Literal["idle", "awaiting_choice", "awaiting_bundle", "planned"] = "idle"
    intent: Intent | None = None
    candidates: list[Option] = Field(default_factory=list)  # every valid option, ranked
    shown: list[Option] = Field(default_factory=list)  # the 1-3 we texted
    bundle: list[Requirement] = Field(default_factory=list)  # multi-area ask: cheapest per area
    plan_id: str | None = None
    residency: str = ""  # "" = not asked yet; see pricing.py
    residency_asked: bool = False
