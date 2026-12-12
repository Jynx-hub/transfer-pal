"""Scripted 3-text demo in mock mode: python -m transfer_pal.demo

Fixed date (2026-12-12) and plan id so the transcript is reproducible.
"""

from __future__ import annotations

import sys
from datetime import date

from .config import Settings
from .linq import OutboundMessage
from .models import PlanEvent
from .plan import coverage_summary
from .services import build_services

STUDENT = "+15125550123"
DEMO_DATE = date(2026, 12, 12)
SCRIPT = [
    "need a humanities credit for UT, fully online at Dallas College this spring, cheapest",
    "2",
    "does HIST 11 at Santa Monica College count at UT?",
]


def run(out=print) -> int:
    def show(msg: OutboundMessage) -> None:
        for i, line in enumerate(msg.text.splitlines()):
            out(("  PAL  > " if i == 0 else "         ") + line)

    svc = build_services(
        Settings(mode="mock"), today=lambda: DEMO_DATE, new_id=lambda: "demo-plan", on_deliver=show
    )
    out("=== Transfer Pal demo (mock mode: fixtures are SAMPLE DATA) ===")
    for text in SCRIPT:
        out(f"  YOU  > {text}")
        svc.bot.handle_inbound(STUDENT, STUDENT, text)
        out("")

    plan = svc.store.get_plan("demo-plan")
    if plan is None:
        out("!! no plan was created")
        return 1
    chosen = plan.requirements[0].chosen
    out(f"--- event: CRN {chosen.crn} at {chosen.college_name} just filled (local re-solve) ---")
    svc.bot.handle_plan_event(plan.id, PlanEvent(type="section_filled", college_key=chosen.college_key, crn=chosen.crn))
    out("")

    plan = svc.store.get_plan("demo-plan")
    covered, missing = coverage_summary(plan)
    html = svc.plan_builder.render_html(plan)
    out(f"=== plan page {svc.settings.public_base_url}/plan/{plan.id} (revision {plan.revision}, {len(html)} bytes) ===")
    for req in plan.requirements:
        c = req.chosen
        out(f"  {req.label}: {c.course} @ {c.college_name}, CRN {c.crn}, ${c.price_usd:,.0f} → UT {c.ut_course}" if c else f"  {req.label}: unmet")
    out(f"  covered: {', '.join(covered)}")
    out(f"  missing: {', '.join(missing)}")
    luxor_calls = getattr(svc.browser, "calls", [])
    out(f"  MockLuxorBrowser calls (fixtures, no real sandbox): {len(luxor_calls)}; plan publishes: {len(svc.plan_builder.published)}")
    out(f"  outbound texts: {len(svc.messenger.outbox)}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
