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
from .pricing import TIER_LABELS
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
        return render_plan_html(plan, badge)


PAGE_CSS = """
*{box-sizing:border-box}
body{font:16px/1.5 -apple-system,system-ui,sans-serif;max-width:880px;margin:1.5rem auto;padding:0 1rem;color:#1d1d1f}
h1{font-size:1.5rem;margin:0 0 .25rem} h2{font-size:1.1rem;margin:1.75rem 0 .5rem}
.meta{color:#555;margin:0} .top{display:flex;gap:1rem;align-items:flex-start;justify-content:space-between;flex-wrap:wrap}
button{font:inherit;padding:.4rem .8rem;border-radius:8px;border:1px solid #c9dcff;background:#f2f7ff;color:#0a58ca;cursor:pointer}
table{border-collapse:collapse;width:100%;margin:1rem 0} th,td{border-bottom:1px solid #e3e3e3;padding:.55rem .5rem;text-align:left;vertical-align:top}
th{font-size:.85rem;color:#555;font-weight:600}
tr.unmet td{color:#a33} small{color:#555}
.sample{background:#fff8e1;border:1px solid #f0d58c;padding:.55rem .75rem;border-radius:8px}
.badge{color:#555;font-size:.9rem}
.bar{height:12px;background:#eee;border-radius:6px;overflow:hidden;display:flex}
.bar span{display:block;height:100%} .bar .done{background:#1a7f37} .bar .planned{background:#4c9aff}
.legend{font-size:.85rem;color:#555;margin:.35rem 0 0}
.areas{list-style:none;padding:0;margin:.75rem 0;display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:.4rem}
.areas li{padding:.4rem .6rem;border-radius:8px;border:1px solid #e3e3e3}
.areas li.covered{border-color:#a7d8b4;background:#f0faf3} .areas li.partial{border-color:#f0d58c;background:#fffbea}
.areas .st{float:right;font-size:.8rem;color:#555}
@media (max-width:640px){
  thead{display:none} table,tbody,tr,td{display:block;width:100%}
  tr{border:1px solid #e3e3e3;border-radius:10px;margin:0 0 .75rem;padding:.35rem .25rem}
  td{border:0;padding:.2rem .5rem} td::before{content:attr(data-label);display:block;font-size:.75rem;color:#777}
}
"""

COPY_JS = """
document.getElementById('copy').addEventListener('click', function () {
  var b = this, url = location.href;
  function done(ok) { b.textContent = ok ? 'Link copied' : 'Copy failed: ' + url; }
  if (navigator.clipboard) { navigator.clipboard.writeText(url).then(function(){done(true)}, function(){done(false)}); }
  else { done(false); }
});
"""


def _state_label(s: AreaStatus) -> str:
    if s.state == "missing":
        return "missing"
    parts = []
    if s.done:
        parts.append(f"{min(s.done, s.required)} done (you said)")
    if s.planned and s.total > min(s.done, s.required):
        parts.append(f"{s.total - min(s.done, s.required)} planned")
    detail = ", ".join(parts)
    head = "covered" if s.state == "covered" else f"{s.total}/{s.required}"
    return f"{head}: {detail}" if detail else head


def render_plan_html(plan: Plan, badge: str | None = None) -> str:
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
            if o.price_usd is not None:
                tier = TIER_LABELS.get(o.price_tier or "in_district", "in-district")
                price += f"<br><small>{e(tier)}, sample rate</small>"
            links = (
                f'<a href="{e(_safe_url(o.ate_source_url))}">ATE source</a> · '
                f'<a href="{e(_safe_url(o.class_search_url))}">class search</a>'
            )
            ut = e(o.ut_course)
        else:
            course, where, details, price, links, ut = "No option left", "", "", "", "", ""
        rows.append(
            f"<tr class='{e(req.status)}'><td data-label='Requirement'>{e(req.label)}</td>"
            f"<td data-label='Class'>{course}</td>"
            f"<td data-label='Where'>{where}<br><small>{details}</small></td><td data-label='Price'>{price}</td>"
            f"<td data-label='UT credit'>{ut}</td><td data-label='Links'>{links}</td></tr>"
        )
    statuses = coverage(plan)
    required = sum(s.required for s in statuses)
    done = sum(min(s.done, s.required) for s in statuses)
    total = sum(s.total for s in statuses)
    covered_areas = sum(1 for s in statuses if s.state == "covered")
    pct_done = round(100 * done / required) if required else 0
    pct_planned = round(100 * (total - done) / required) if required else 0
    areas = "".join(
        f"<li class='{s.state}'>{e(s.label)} ({e(s.code)})<span class='st'>{e(_state_label(s))}</span></li>"
        for s in statuses
    )
    history = "".join(f"<li>{e(h)}</li>" for h in plan.history)
    sample = any(r.chosen and r.chosen.sample_data for r in plan.requirements) or not plan.requirements
    badge_html = f"<p class='badge'>{e(badge)}</p>" if badge else ""
    sample_html = (
        "<p class='sample'><strong>SAMPLE DATA.</strong> Equivalencies, sections, seats and prices on this "
        "page come from demo fixtures, not real UT records. Confirm in ATE before you enroll.</p>"
        if sample
        else ""
    )
    table = (
        "<table><thead><tr><th>Requirement</th><th>Class</th><th>Where</th><th>Price</th><th>UT credit</th>"
        f"<th>Links</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
        if rows
        else "<p class='meta'>No classes picked yet. Text Transfer Pal the UT credit you need.</p>"
    )
    self_reported = (
        "<p class='legend'>\"Done (you said)\" is what you told Transfer Pal. It doesn't check transcripts.</p>"
        if done
        else ""
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Transfer Pal plan</title>
<style>{PAGE_CSS}</style></head><body>
<div class="top"><div><h1>Your UT transfer plan</h1>
<p class="meta">{e(plan.term)} · {e(MODALITY_LABELS.get(plan.modality, plan.modality))} · revision {plan.revision}</p></div>
<button id="copy" type="button">Copy link</button></div>
{sample_html}
{table}
<h2>UT core tracker</h2>
<p class="meta"><strong>{covered_areas} of {len(statuses)}</strong> core areas covered · {total} of {required} core courses done or planned</p>
<div class="bar" role="img" aria-label="{total} of {required} core courses done or planned">
<span class="done" style="width:{pct_done}%"></span><span class="planned" style="width:{pct_planned}%"></span></div>
<p class="legend">Green: done (you said). Blue: planned here.</p>
<ul class="areas">{areas}</ul>
{self_reported}
<p class="meta">First-Year Signature Course (090) has to be taken at UT, so it isn't tracked here.</p>
<h2>History</h2><ul>{history}</ul>
{badge_html}
<script>{COPY_JS}</script>
</body></html>"""


def _safe_url(url: str) -> str:
    """Only http(s) links are clickable; a scraped javascript: URL becomes inert."""
    return url if url.lower().startswith(("https://", "http://")) else "#"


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
