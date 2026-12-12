"""Residency-aware pricing (in-district, out-of-district, out-of-state).

Texas community colleges charge by residency. Section prices in the fixtures are in-district totals
for a 3-credit course; other tiers add the per-credit difference from `tuition_per_credit` in
colleges.json. All of those rates are SAMPLE DATA.

A chat's residency is a short string:
  ""            not asked yet (prices shown as in-district, and the bot asks once)
  "in"          in-district everywhere
  "out"         Texas resident, out of district everywhere
  "state"       out of state
  "home:<key>"  lives in that college's district: in-district there, out-of-district elsewhere
"""

from __future__ import annotations

import re

from .catalog import colleges, get_college, match_college
from .models import Option

CREDITS = 3
TIER_LABELS = {"in_district": "in-district", "out_of_district": "out-of-district", "out_of_state": "out-of-state"}

OUT_OF_STATE_RE = re.compile(r"\b(out[- ]of[- ]state|not from texas|international student|non[- ]?resident)\b")
OUT_OF_DISTRICT_RE = re.compile(r"\b(out[- ]of[- ](district|county)|outside (the|that|their|any) district)\b")
IN_DISTRICT_RE = re.compile(r"\b(in[- ]district|in[- ]county)\b")
LIVE_IN_RE = re.compile(r"\b(?:i live in|live in|i'm in|im in|i am in|based in|my home is in)\s+([a-z .'-]+)")


def detect_residency(lower: str) -> str | None:
    if OUT_OF_STATE_RE.search(lower):
        return "state"
    if OUT_OF_DISTRICT_RE.search(lower):
        return "out"
    if IN_DISTRICT_RE.search(lower):
        return "in"
    if m := LIVE_IN_RE.search(lower):
        place = m.group(1).strip()
        cities = sorted(
            ((city, c.key) for c in colleges().values() for city in c.district_cities),
            key=lambda p: len(p[0]),
            reverse=True,
        )
        for city, key in cities:
            if re.search(rf"\b{re.escape(city)}\b", place):
                return f"home:{key}"
        college = match_college(place)
        if college and college.tuition_per_credit:
            return f"home:{college.key}"
    return None


def tier_for(residency: str, college_key: str) -> str:
    if residency == "out":
        return "out_of_district"
    if residency == "state":
        return "out_of_state"
    if residency.startswith("home:"):
        return "in_district" if residency == f"home:{college_key}" else "out_of_district"
    return "in_district"


def describe(residency: str) -> str:
    if residency.startswith("home:"):
        college = get_college(residency.split(":", 1)[1])
        name = college.name if college else "that college"
        return f"in-district at {name}, out-of-district everywhere else"
    return TIER_LABELS[tier_for(residency, "")]


def reprice(option: Option, residency: str) -> Option:
    """A copy of `option` priced for this residency. Options with no live price stay unpriced."""
    base = option.base_price_usd if option.base_price_usd is not None else option.price_usd
    college = get_college(option.college_key)
    if base is None or college is None or not college.tuition_per_credit:
        return option
    tier = tier_for(residency, option.college_key)
    rates = college.tuition_per_credit
    price = base + CREDITS * (rates.get(tier, rates["in_district"]) - rates["in_district"])
    return option.model_copy(update={"base_price_usd": base, "price_usd": round(price, 2), "price_tier": tier})


def reprice_all(options: list[Option], residency: str) -> list[Option]:
    return [reprice(o, residency) for o in options]
