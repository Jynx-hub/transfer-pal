"""Plan pages and the requirement tracker.

`PlanPageBuilder` is the interface. `LocalPlanPage` server-renders HTML at /plan/{id} (no login,
shareable by unguessable id). `ShelledPlanPage` is the Shelled power-up: a stateful requirement
tracker that re-solves the plan when a section fills or ATE says there is no equivalent. The
re-solve logic runs locally; publishing to Shelled is a TODO(real) hook.
"""

from __future__ import annotations

import html
import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from .catalog import core_areas, ut_course_core
from .models import MODALITY_LABELS, Option, Plan, PlanChange, PlanEvent
from .ranking import sort_options

log = logging.getLogger(__name__)


class PlanPageBuilder(Protocol):
    def publish(self, plan: Plan) -> str:
        """Make the plan viewable and return its shareable URL."""
        ...

    def render_html(self, plan: Plan) -> str: ...

    def apply_event(self, plan: Plan, event: PlanEvent) -> list[PlanChange]:
        """Update the plan for an outside event. Returns what changed."""
        ...


# --- coverage --------------------------------------------------------------------------------


@dataclass
class AreaStatus:
    code: str
    label: str
    planned: int  # distinct UT courses picked in this plan
    required: int
    done: int = 0  # courses the student told us they already have (self-reported)

    @property
    def total(self) -> int:
        return min(self.required, self.planned + self.done)

    @property
    def state(self) -> str:
        if self.total >= self.required:
            return "covered"
        return "partial" if self.total else "missing"

    @property
    def display(self) -> str:
        base = f"{self.label} ({self.code})"
        return f"{base} {self.total}/{self.required}" if self.state == "partial" else base


def coverage(plan: Plan) -> list[AreaStatus]:
    # Count distinct UT courses: taking GOV 310L twice doesn't fill the 2-course 070 area.
    planned: dict[str, set[str]] = {}
    for req in plan.requirements:
        if req.chosen:
            for code in req.chosen.ut_core:
                planned.setdefault(code, set()).add(req.chosen.ut_course)
    done: dict[str, set[str]] = {}
    for course in plan.completed_courses:
        for code in ut_course_core(course):
            done.setdefault(code, set()).add(course)
    out = []
    for a in core_areas().values():
        done_courses = done.get(a.code, set())
        out.append(
            AreaStatus(
                a.code,
                a.label,
                len(planned.get(a.code, set()) - done_courses),
                a.required_courses,
                len(done_courses) + plan.completed_areas.get(a.code, 0),
            )
        )
    return out


def coverage_summary(plan: Plan) -> tuple[list[str], list[str]]:
    """(covered, still missing) as display strings. Partial areas count as missing."""
    statuses = coverage(plan)
    covered = [s.display for s in statuses if s.state == "covered"]
    missing = [s.display for s in statuses if s.state != "covered"]
    return covered, missing


# --- re-solve --------------------------------------------------------------------------------


def _hit(option: Option, event: PlanEvent) -> bool:
    if option.college_key != event.college_key:
        return False
    if event.type == "section_filled":
        return option.crn is not None and option.crn == event.crn
    return option.course.replace(" ", "").upper() == (event.course or "").replace(" ", "").upper()


def resolve(plan: Plan, event: PlanEvent) -> list[PlanChange]:
    """Rule out every option the event invalidates; swap in the cheapest valid alternative."""
    changes: list[PlanChange] = []
    for req in plan.requirements:
        for alt in req.alternatives:
            if _hit(alt, event) and alt.key not in req.excluded:
                req.excluded.append(alt.key)
        if not (req.chosen and _hit(req.chosen, event)):
            continue
        old = req.chosen
        if old.key not in req.excluded:
            req.excluded.append(old.key)
        if event.type == "section_filled":
            old = old.model_copy(update={"seats_open": 0})
        nxt = next(
            (
                o
                for o in sort_options(req.alternatives)
                if o.key not in req.excluded and (o.seats_open is None or o.seats_open > 0)
            ),
            None,
        )
        req.chosen = nxt
        req.status = "planned" if nxt else "unmet"
        reason = (
            f"CRN {event.crn} filled"
            if event.type == "section_filled"
            else f"ATE says no UT equivalent for {event.course}"
        )
        changes.append(PlanChange(requirement=req.label, reason=reason, old=old, new=nxt))
        swapped = f"swapped to {nxt.course} @ {nxt.college_name}" if nxt else "no alternative left"
        plan.history.append(f"{reason}: {old.course} @ {old.college_name} dropped, {swapped}")
    if changes:
        plan.revision += 1
    return changes


# --- renderers -------------------------------------------------------------------------------


def _money(v: float | None) -> str:
    return f"${v:,.0f}" if v is not None else "check class search"


class LocalPlanPage:
    """Default renderer: plain server-rendered HTML at {base_url}/plan/{id}."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def url_for(self, plan: Plan) -> str:
        return f"{self.base_url}/plan/{plan.id}"

    def publish(self, plan: Plan) -> str:
        return self.url_for(plan)

    def apply_event(self, plan: Plan, event: PlanEvent) -> list[PlanChange]:
        return resolve(plan, event)

    def render_html(self, plan: Plan, badge: str | None = None) -> str:
        e = html.escape
        rows = []
        for req in plan.requirements:
            o = req.chosen
            if o:
                course = f"{e(o.course)} {e(o.title)}"
                where = e(o.college_name)
                details = " · ".join(
                    filter(
                        None,
                        [
                            f"CRN {e(o.crn)}" if o.crn else None,
                            e(MODALITY_LABELS.get(o.modality or "", o.modality or "")) or None,
                            f"{o.seats_open} seats" if o.seats_open is not None else None,
                        ],
                    )
                )
                price = _money(o.price_usd)
                links = (
                    f'<a href="{e(o.ate_source_url)}">ATE source</a> · '
                    f'<a href="{e(o.class_search_url)}">class search</a>'
                )
                ut = e(o.ut_course)
            else:
                course, where, details, price, links, ut = "No option left", "", "", "", "", ""
            rows.append(
                f"<tr class='{e(req.status)}'><td>{e(req.label)}</td><td>{course}</td>"
                f"<td>{where}<br><small>{details}</small></td><td>{price}</td>"
                f"<td>{ut}</td><td>{links}</td></tr>"
            )
        statuses = coverage(plan)
        cov = "".join(
            f"<li class='{s.state}'>{e(s.display)}: {s.state}</li>" for s in statuses
        )
        history = "".join(f"<li>{e(h)}</li>" for h in plan.history)
        sample = any(
            r.chosen and r.chosen.sample_data for r in plan.requirements
        ) or not plan.requirements
        badge_html = f"<p class='badge'>{e(badge)}</p>" if badge else ""
        sample_html = (
            "<p class='sample'><strong>SAMPLE DATA.</strong> Equivalencies, sections and prices on this "
            "page come from demo fixtures, not real UT records. Confirm in ATE before you enroll.</p>"
            if sample
            else ""
        )
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Transfer Pal plan</title>
<style>
body{{font:16px/1.5 -apple-system,system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;color:#1d1d1f}}
h1{{font-size:1.5rem;margin-bottom:.25rem}} .meta{{color:#555;margin-top:0}}
table{{border-collapse:collapse;width:100%;margin:1rem 0}} td,th{{border-bottom:1px solid #e3e3e3;padding:.5rem;text-align:left;vertical-align:top}}
tr.unmet td{{color:#a33}} li.covered{{color:#1a7f37}} li.partial{{color:#9a6700}} li.missing{{color:#666}}
.sample{{background:#fff8e1;border:1px solid #f0d58c;padding:.5rem .75rem;border-radius:6px}} .badge{{color:#555;font-size:.9rem}}
</style></head><body>
<h1>Your UT transfer plan</h1>
<p class="meta">{e(plan.term)} · {e(MODALITY_LABELS.get(plan.modality, plan.modality))} · revision {plan.revision}</p>
{sample_html}
<table><thead><tr><th>Requirement</th><th>Class</th><th>Where</th><th>Price</th><th>UT credit</th><th>Links</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<h2>UT core tracker</h2><ul>{cov}</ul>
<p class="meta">First-Year Signature Course (090) has to be taken at UT, so it isn't tracked here.</p>
<h2>History</h2><ul>{history}</ul>
{badge_html}
</body></html>"""


class ShelledPlanPage:
    """Shelled power-up: stateful requirement tracker + plan page.

    Re-solving happens locally in `resolve`. In real mode each new revision is also pushed to
    Shelled via `_publish_to_shelled`. Config: SHELLED_API_BASE, SHELLED_API_KEY.
    """

    BADGE = "Requirement tracker powered by Shelled"
    # Never claim a sponsor integration that didn't run: mock mode doesn't call Shelled.
    MOCK_BADGE = "Mock mode: re-solve runs locally; this plan is not published to Shelled"

    def __init__(
        self,
        renderer: LocalPlanPage,
        api_base: str = "",
        api_key: str = "",
        mock: bool = True,
        client: httpx.Client | None = None,
    ) -> None:
        self._renderer = renderer
        self._api_base = api_base.rstrip("/")
        self._api_key = api_key
        self._mock = mock
        self._client = client
        self.published: list[tuple[str, int]] = []  # (plan id, revision) - handy in tests

    def publish(self, plan: Plan) -> str:
        url = self._renderer.publish(plan)
        if not self._mock:
            self._publish_to_shelled(plan, url)
        self.published.append((plan.id, plan.revision))
        return url

    def render_html(self, plan: Plan) -> str:
        return self._renderer.render_html(plan, badge=self.MOCK_BADGE if self._mock else self.BADGE)

    def apply_event(self, plan: Plan, event: PlanEvent) -> list[PlanChange]:
        # The caller re-publishes when changes come back, which pushes the new revision.
        return resolve(plan, event)

    def _publish_to_shelled(self, plan: Plan, url: str) -> None:
        # TODO(real): replace with Shelled's documented publish/update call once Steven signs
        # in. Payload: the plan JSON plus the local URL as the canonical link.
        if not (self._api_base and self._api_key):
            log.warning("Shelled not configured; plan %s served locally only", plan.id)
            return
        client = self._client or httpx.Client(timeout=10.0)
        resp = client.put(
            f"{self._api_base}/plans/{plan.id}",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={"plan": plan.model_dump(), "url": url},
        )
        resp.raise_for_status()
