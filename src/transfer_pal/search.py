"""Combine ATE equivalencies with live schedules into candidate options."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .ate import AteAdapter, AteUnavailable, UnknownInstitution, counting_equivalencies
from .catalog import College, get_college, live_colleges
from .logs import log_event
from .models import Intent, Option
from .schedules import ScheduleAdapter, ScheduleUnavailable

log = logging.getLogger(__name__)


@dataclass
class SearchResult:
    options: list[Option] = field(default_factory=list)
    no_live_schedule: list[College] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def find_options(
    intent: Intent, ate: AteAdapter, schedules: dict[str, ScheduleAdapter]
) -> SearchResult:
    result = SearchResult()
    targets = [get_college(intent.college)] if intent.college else live_colleges()
    for college in targets:
        if college is None:
            continue
        try:
            rows = ate.lookup(college.key)
        except (UnknownInstitution, AteUnavailable) as exc:
            log_event(log, "ate_lookup_failed", logging.WARNING, college=college.key, error=type(exc).__name__)
            result.errors.append(f"ATE lookup failed for {college.name}")
            continue
        eqs = {e.course: e for e in counting_equivalencies(rows, intent.ut_core_area, intent.ut_course)}
        if not eqs:
            continue

        adapter = schedules.get(college.key)
        if adapter is None:
            result.no_live_schedule.append(college)
            for eq in eqs.values():
                result.options.append(
                    Option(
                        college_key=college.key,
                        college_name=college.name,
                        course=eq.course,
                        title=eq.title,
                        ut_course=eq.ut_course or "",
                        ut_core=eq.ut_core,
                        term=intent.term,
                        class_search_url=college.class_search_url,
                        ate_source_url=eq.source_url,
                        sample_data=eq.sample_data,
                    )
                )
            continue

        try:
            sections = adapter.sections(intent.term)
        except ScheduleUnavailable as exc:
            log_event(log, "schedule_failed", logging.WARNING, college=college.key, error=type(exc).__name__)
            result.errors.append(f"Couldn't load the {college.name} schedule")
            continue
        for sec in sections:
            eq = eqs.get(sec.course)
            if eq is None or sec.seats_open <= 0:
                continue
            if intent.modality != "any" and sec.modality != intent.modality:
                continue
            result.options.append(
                Option(
                    college_key=college.key,
                    college_name=college.name,
                    course=sec.course,
                    title=sec.title,
                    ut_course=eq.ut_course or "",
                    ut_core=eq.ut_core,
                    term=sec.term,
                    modality=sec.modality,
                    crn=sec.crn,
                    seats_open=sec.seats_open,
                    price_usd=sec.price_usd,
                    class_search_url=college.class_search_url,
                    ate_source_url=eq.source_url,
                    sample_data=eq.sample_data,
                )
            )
    return result
