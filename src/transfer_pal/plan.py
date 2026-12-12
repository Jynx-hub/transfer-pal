"""Plan pages and the requirement tracker.

`PlanPageBuilder` is the interface. `LocalPlanPage` server-renders HTML at /plan/{token} (no login;
the link carries the plan as a signed token, so any server instance can render it). `TrackedPlanPage` adds the stateful requirement tracker that
re-solves the plan when a section fills or ATE says there is no equivalent. All of it runs on
Transfer Pal's own server. Nothing here calls Shelled: the Shelled power-up is a build proof (use
Shelled to build part of the product), described in docs/POWERUP_PROOF_PLAN.md.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Protocol

from . import ui
from .catalog import core_areas, ut_course_core
from .config import DEFAULT_ATE_SOURCE_URL, DEV_PLAN_LINK_KEY
from .models import MODALITY_LABELS, Option, Plan, PlanChange, PlanEvent, Requirement
from .planlink import decode_plan, encode_plan
from .pricing import TIER_LABELS
from .ranking import sort_options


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
    """Default renderer: server-rendered HTML at {base_url}/plan/{token}.

    The link carries the plan itself as a signed token (see planlink.py), so it opens on any
    server instance without a database lookup.
    """

    def __init__(
        self,
        base_url: str,
        key: bytes = DEV_PLAN_LINK_KEY,
        contact_number: str = "",
        ate_source_url: str = DEFAULT_ATE_SOURCE_URL,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.contact_number = contact_number
        self.ate_source_url = ate_source_url

    def url_for(self, plan: Plan) -> str:
        return f"{self.base_url}/plan/{encode_plan(plan, self.key, self.ate_source_url)}"

    def publish(self, plan: Plan) -> str:
        return self.url_for(plan)

    def decode(self, token: str) -> Plan | None:
        return decode_plan(token, self.key, self.ate_source_url)

    def apply_event(self, plan: Plan, event: PlanEvent) -> list[PlanChange]:
        return resolve(plan, event)

    def render_html(self, plan: Plan, badge: str | None = None) -> str:
        return render_plan_html(plan, badge, contact_number=self.contact_number)


PAGE_CSS = """
.head{padding:8px 0 20px}
.head h1{font-size:clamp(1.7rem,6vw,2.2rem);margin:0 0 12px}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.sample{margin:0 0 18px}
.summary{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:0 0 18px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:12px 14px}
.stat b{display:block;font-size:1.35rem;line-height:1.2;font-variant-numeric:tabular-nums}
.stat span{font-size:.82rem;color:var(--muted)}
.actions{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 28px}
.actions .btn{flex:1 1 200px}
.classes{display:grid;gap:16px;margin:0 0 32px}
.cls .req{font-size:.85rem;font-weight:600;color:var(--accent-ink);text-transform:uppercase;letter-spacing:.04em}
.cls h2{font-size:1.45rem;margin:6px 0 2px}
.cls .title{font-size:1.05rem;margin:0 0 4px}
.cls .school{color:var(--muted);margin:0 0 14px}
.kv{display:grid;gap:12px;margin:0 0 14px}
.kv div{background:var(--bg);border-radius:12px;padding:10px 12px}
.kv dt{font-size:.8rem;color:var(--muted);margin:0}
.kv dd{margin:2px 0 0;font-weight:600}
.kv small{display:block;font-weight:400;color:var(--muted)}
.facts{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:.92rem;color:var(--muted);margin:0 0 16px;padding:0;list-style:none}
.next h3{font-size:1rem;margin:0 0 6px}
.next ol{margin:0;padding-left:22px}
.next li{margin:6px 0}
.cls.unmet{border-color:var(--warn-line);background:var(--warn-bg)}
.cls.unmet h2{color:var(--warn-ink)}
.tracker h2{font-size:1.3rem;margin:0 0 8px}
.bar{height:12px;background:var(--line);border-radius:6px;overflow:hidden;display:flex;margin:10px 0 0}
.bar span{display:block;height:100%} .bar .done{background:var(--ok)} .bar .planned{background:var(--accent)}
.legend{font-size:.85rem;color:var(--muted);margin:8px 0 0}
details{margin-top:14px;border-top:1px solid var(--line);padding-top:10px}
summary{cursor:pointer;font-weight:600;min-height:44px;display:flex;align-items:center}
.areas{list-style:none;padding:0;margin:8px 0;display:grid;gap:8px}
.areas li{padding:10px 12px;border-radius:12px;border:1px solid var(--line);display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
.areas li.covered{border-color:var(--ok);background:var(--ok-soft)} .areas li.partial{border-color:var(--warn-line);background:var(--warn-bg)}
.areas .st{font-size:.85rem;color:var(--muted)}
.hist{margin:8px 0;padding-left:20px;color:var(--muted);font-size:.92rem}
.badge{font-size:.85rem;color:var(--muted);text-align:center;margin-top:18px}
@media (min-width:640px){.kv{grid-template-columns:1fr 1fr}.areas{grid-template-columns:1fr 1fr}}
"""

COPY_JS = """
document.getElementById('copy').addEventListener('click', function () {
  var b = this, url = location.href;
  function done(ok) { b.textContent = ok ? 'Link copied' : 'Copy failed: ' + url; }
  function copy() {
    if (navigator.clipboard) { navigator.clipboard.writeText(url).then(function(){done(true)}, function(){done(false)}); }
    else { done(false); }
  }
  if (navigator.share) { navigator.share({title: document.title, url: url}).catch(function (err) { if (!err || err.name !== 'AbortError') { copy(); } }); }
  else { copy(); }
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


def _core_words(o: Option, fallback: str) -> str:
    areas = core_areas()
    names = [areas[c].display for c in o.ut_core if c in areas]
    return ", ".join(names) or fallback


def _price_html(o: Option) -> str:
    e = html.escape
    if o.price_usd is None:
        return "Price not listed<small>check the class search</small>"
    tier = TIER_LABELS.get(o.price_tier or "in_district", "in-district")
    return f"{_money(o.price_usd)}<small>{e(tier)}, sample rate</small>"


def _class_card(req: Requirement, sample: bool) -> str:
    e = html.escape
    o = req.chosen
    if o is None:
        return (
            f"<article class='card cls unmet'><p class='req'>{e(req.label)}</p>"
            "<h2>No option left, text me for another</h2>"
            "<p class='school'>Everything on my list for this credit is full or doesn't transfer. "
            "Text Transfer Pal this UT credit again and I'll search for a new class.</p></article>"
        )
    facts = [
        e(MODALITY_LABELS.get(o.modality or "", o.modality or "")).capitalize() if o.modality else None,
        f"{o.seats_open} seats open" if o.seats_open is not None else None,
        f"CRN {e(o.crn)}" if o.crn else None,
    ]
    facts_html = "".join(f"<li>{f}</li>" for f in facts if f)
    crn = f" with CRN <strong>{e(o.crn)}</strong>" if o.crn else ""
    note = " (sample data)" if sample else ""
    took = f"I took {o.course} at {o.college_name}"
    return f"""<article class="card cls"><p class="req">{e(req.label)}</p>
<h2>{e(o.course)}</h2><p class="title">{e(o.title)}</p><p class="school">{e(o.college_name)}</p>
<dl class="kv"><div><dt>Fills UT credit</dt><dd>{e(o.ut_course)}<small>{e(_core_words(o, req.label))}</small></dd></div>
<div><dt>Cost</dt><dd>{_price_html(o)}</dd></div></dl>
<ul class="facts">{facts_html}</ul>
<div class="next"><h3>Next steps</h3><ol>
<li>Confirm {e(o.course)} = UT {e(o.ut_course)} in <a href="{e(_safe_url(o.ate_source_url))}">UT's ATE</a>{note}.</li>
<li>Register at <a href="{e(_safe_url(o.class_search_url))}">{e(o.college_name)} class search</a>{crn}.</li>
<li>After you finish, text Transfer Pal &ldquo;{e(took)}&rdquo; so your tracker updates.</li>
</ol></div></article>"""


def _total(plan: Plan) -> str:
    picked = [r.chosen for r in plan.requirements if r.chosen]
    if not picked:
        return "$0"
    known = [o.price_usd for o in picked if o.price_usd is not None]
    unknown = len(picked) - len(known)
    if not known:
        return "Not listed"
    return _money(sum(known)) + (f" + {unknown} unpriced" if unknown else "")


def render_plan_html(plan: Plan, badge: str | None = None, contact_number: str = "") -> str:
    e = html.escape
    sample = any(r.chosen and r.chosen.sample_data for r in plan.requirements) or not plan.requirements
    cards = "".join(_class_card(req, sample) for req in plan.requirements)
    statuses = coverage(plan)
    required = sum(s.required for s in statuses)
    done = sum(min(s.done, s.required) for s in statuses)
    total = sum(s.total for s in statuses)
    covered_areas = sum(1 for s in statuses if s.state == "covered")
    pct_done = round(100 * done / required) if required else 0
    pct_planned = round(100 * (total - done) / required) if required else 0
    areas = "".join(
        f"<li class='{s.state}'><span>{e(s.label)} ({e(s.code)})</span><span class='st'>{e(_state_label(s))}</span></li>"
        for s in statuses
    )
    history = "".join(f"<li>{e(h)}</li>" for h in plan.history)
    history_html = f"<details><summary>History</summary><ul class='hist'>{history}</ul></details>" if history else ""
    badge_html = f"<p class='badge'>{e(badge)}</p>" if badge else ""
    sample_html = (
        "<p class='sample'><strong>SAMPLE DATA.</strong> Equivalencies, sections, seats and prices on this "
        "page come from demo fixtures, not real UT records. Confirm in ATE before you enroll.</p>"
        if sample
        else ""
    )
    classes = (
        f"<section class='classes' aria-label='Your classes'>{cards}</section>"
        if cards
        else "<p class='card muted'>No classes picked yet. Text Transfer Pal the UT credit you need.</p>"
    )
    self_reported = (
        "<p class='legend'>\"Done (you said)\" is what you told Transfer Pal. It doesn't check transcripts.</p>"
        if done
        else ""
    )
    sms = (
        f'<a class="btn btn-ghost" href="{e(ui.sms_href(contact_number))}">Text Transfer Pal to add a class</a>'
        if contact_number
        else ""
    )
    chips = "".join(
        f"<span class='chip'>{e(c)}</span>"
        for c in (plan.term, MODALITY_LABELS.get(plan.modality, plan.modality).capitalize())
        if c
    )
    n_classes = sum(1 for r in plan.requirements if r.chosen)
    body = f"""<div class="wrap narrow">{ui.topbar()}
<main>
<header class="head"><h1>Your UT transfer plan</h1><div class="chips">{chips}</div></header>
{sample_html}
<div class="summary">
<div class="stat"><b>{n_classes}</b><span>class{"" if n_classes == 1 else "es"}</span></div>
<div class="stat"><b>{e(_total(plan))}</b><span>estimated total</span></div>
<div class="stat"><b>{covered_areas} of {len(statuses)}</b><span>UT core areas</span></div>
</div>
<div class="actions"><button id="copy" class="btn btn-primary" type="button">Share / Copy link</button>{sms}</div>
{classes}
<section class="card tracker" aria-labelledby="tracker"><h2 id="tracker">UT core tracker</h2>
<p class="muted"><strong>{covered_areas} of {len(statuses)}</strong> core areas covered · {total} of {required} core courses done or planned</p>
<div class="bar" role="img" aria-label="{total} of {required} core courses done or planned">
<span class="done" style="width:{pct_done}%"></span><span class="planned" style="width:{pct_planned}%"></span></div>
<p class="legend">Green: done (you said). Blue: planned here.</p>
{self_reported}
<details><summary>All 8 core areas</summary><ul class="areas">{areas}</ul>
<p class="legend">First-Year Signature Course (090) has to be taken at UT, so it isn't tracked here.</p></details>
{history_html}
</section>
{badge_html}
</main>
{ui.footer(f"<p class='small'>Plan v{plan.revision}</p>")}</div>"""
    return ui.page("Your UT transfer plan · Transfer Pal", body, css=PAGE_CSS, script=COPY_JS, noindex=True)


def _safe_url(url: str) -> str:
    """Only http(s) links are clickable; a scraped javascript: URL becomes inert."""
    return url if url.lower().startswith(("https://", "http://")) else "#"


class TrackedPlanPage:
    """Requirement tracker + plan page: publish, render, and re-solve on outside events.

    Runs entirely on Transfer Pal's server. (It used to be called ShelledPlanPage and had a
    placeholder "publish to Shelled" API call; there's no evidence Shelled hosts plan pages, so
    that call was removed.)
    """

    MOCK_BADGE = "Mock mode: sample data; re-solve runs locally on Transfer Pal's server"
    BADGE = "Re-solve runs on Transfer Pal's server"

    def __init__(self, renderer: LocalPlanPage, mock: bool = True) -> None:
        self._renderer = renderer
        self._mock = mock
        self.published: list[tuple[str, int]] = []  # (plan id, revision) - handy in tests

    def publish(self, plan: Plan) -> str:
        self.published.append((plan.id, plan.revision))
        return self._renderer.publish(plan)

    def render_html(self, plan: Plan) -> str:
        return self._renderer.render_html(plan, badge=self.MOCK_BADGE if self._mock else self.BADGE)

    def decode(self, token: str) -> Plan | None:
        """The plan inside a stateless /plan/<token> link, or None if it isn't valid."""
        return self._renderer.decode(token)

    def apply_event(self, plan: Plan, event: PlanEvent) -> list[PlanChange]:
        # The caller re-publishes when changes come back.
        return resolve(plan, event)
