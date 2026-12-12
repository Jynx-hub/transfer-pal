"""Rank options: cheapest live price first, then most open seats. Unpriced options go last."""

from __future__ import annotations

from .models import Option


def _sort_key(o: Option) -> tuple:
    priced = o.has_live_data
    return (
        0 if priced else 1,
        o.price_usd if priced else 0.0,
        -(o.seats_open or 0),
        o.college_name,
        o.course,
        o.crn or "",
    )


def sort_options(options: list[Option]) -> list[Option]:
    return sorted(options, key=_sort_key)


def top_choices(options: list[Option], n: int = 3) -> list[Option]:
    """The n best options, at most one section per (college, course) so the list has variety."""
    seen: set[tuple[str, str]] = set()
    picked: list[Option] = []
    for o in sort_options(options):
        k = (o.college_key, o.course)
        if k in seen:
            continue
        seen.add(k)
        picked.append(o)
        if len(picked) == n:
            break
    return picked
