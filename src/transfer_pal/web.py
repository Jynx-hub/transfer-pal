"""Public web pages: the landing page at /, the sample plan and a friendly 404.

Everything here is mock-safe. The sample plan is built from the SAMPLE DATA fixtures on every
request (it's never stored), and the landing page only shows a phone number when one is
configured in real mode.
"""

from __future__ import annotations

import html
from datetime import datetime, timezone

from .ate import FixtureAteAdapter
from .catalog import core_display, live_colleges
from .config import Settings
from .models import Intent, Plan, Requirement
from .ranking import sort_options
from .schedules import FixtureScheduleAdapter
from .search import find_options

SAMPLE_PLAN_ID = "sample"
SAMPLE_TERM = "Spring 2027"
SAMPLE_BADGE = "Sample plan built from demo fixtures. It is not a real student's plan."
# (core area, college key or None for all 4 demo colleges)
SAMPLE_ASKS = [("040", "dallas"), ("070", None), ("060", None)]

EXAMPLES = [
    "need a humanities credit for UT, fully online at Dallas College this spring, cheapest",
    "gov and history, online, cheapest",
    "GOV 310L online",
    "does HIST 1301 at Lone Star count at UT?",
    "I already took HIST 1301 at ACC",
    "I live in Austin",
    "what's left?",
]

STYLE = """
body{font:16px/1.55 -apple-system,system-ui,sans-serif;max-width:720px;margin:2rem auto;padding:0 1rem;color:#1d1d1f}
h1{font-size:1.9rem;margin:.2rem 0} h2{font-size:1.15rem;margin-top:2rem}
.lede{font-size:1.15rem;color:#333} .muted{color:#666;font-size:.92rem}
.sample{background:#fff8e1;border:1px solid #f0d58c;padding:.6rem .8rem;border-radius:8px}
.cta{background:#f2f7ff;border:1px solid #c9dcff;padding:.8rem 1rem;border-radius:8px}
.chat{background:#f6f6f7;border-radius:10px;padding:.8rem 1rem;font-size:.95rem}
.you{color:#0a58ca} .pal{color:#1d1d1f} code{background:#f0f0f0;padding:.05rem .3rem;border-radius:4px}
a{color:#0a58ca}
"""


def build_sample_plan() -> Plan:
    """A demo plan from the fixtures, independent of the running mode and of any user's data."""
    ate = FixtureAteAdapter(Settings().ate_source_url)
    schedules = {c.key: FixtureScheduleAdapter(c.key) for c in live_colleges()}
    plan = Plan(
        id=SAMPLE_PLAN_ID,
        chat_id="sample",
        term=SAMPLE_TERM,
        modality="online",
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    for area, college in SAMPLE_ASKS:
        intent = Intent(kind="find", ut_core_area=area, college=college, term=SAMPLE_TERM, modality="online")
        options = sort_options(find_options(intent, ate, schedules).options)
        if not options:
            continue
        plan.requirements.append(
            Requirement(code=area, kind="core", label=core_display(area), chosen=options[0], alternatives=options[1:])
        )
        plan.history.append(f"Picked {options[0].course} @ {options[0].college_name} for {core_display(area)}")
    return plan


def _page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title><style>{STYLE}</style></head><body>
{body}
</body></html>"""


def render_landing(settings: Settings) -> str:
    e = html.escape
    if settings.linq_from_number and not settings.is_mock:
        cta = (
            f"<p class='cta'><strong>Text {e(settings.linq_from_number)}</strong> from iMessage. "
            "You text first; my first reply never has a link.</p>"
        )
    else:
        cta = (
            "<p class='cta'><strong>The iMessage number isn't live yet.</strong> The Linq sandbox isn't "
            "connected, so this server is running in mock mode. You can read the sample plan below, or run "
            "the chat locally with <code>make chat</code>.</p>"
        )
    examples = "".join(f"<li><code>{e(x)}</code></li>" for x in EXAMPLES)
    return _page(
        "Transfer Pal",
        f"""<h1>Transfer Pal</h1>
<p class="lede">Text it the UT credit you need, and it finds the cheapest class anywhere that actually transfers.</p>
<p>For UT Austin students taking a core class somewhere else: summer at home, or online. Tell it what you
need, it checks UT's transfer equivalency data (ATE) and the college schedules, and texts back the 3
cheapest open sections. Reply 1, 2 or 3 and you get a shareable plan that tracks your UT core.</p>
{cta}
<p class="sample"><strong>Sample data.</strong> Every equivalency, section, seat count and price in this
build is made up for the demo. None of it is a real UT Austin transfer equivalency. Always confirm in ATE
before you enroll.</p>
<h2>How it goes</h2>
<div class="chat">
<div class="you">you &gt; need a humanities credit for UT, fully online at Dallas College this spring, cheapest</div>
<div class="pal">pal &gt; Checking UT's transfer database and the live schedule...</div>
<div class="pal">pal &gt; ATE says these count for UT core Humanities (040) (sample data). 1) ENGL 2322 … $237 · 2) ENGL 2327 … $251 · 3) ENGL 2332 … $262. Reply 1-3</div>
<div class="you">you &gt; 2</div>
<div class="pal">pal &gt; Locked in #2: ENGL 2327 … Covers: Humanities (040). Still missing: …</div>
<div class="pal">pal &gt; Your plan (shareable, no login): <a href="/plan/{SAMPLE_PLAN_ID}">sample plan</a></div>
</div>
<p>If a section fills up later, your plan re-solves to the next cheapest option and you get a "Heads up" text.</p>
<h2>Things you can text</h2>
<ul>{examples}</ul>
<p><a href="/plan/{SAMPLE_PLAN_ID}">See a sample plan →</a></p>
<h2>Privacy</h2>
<p class="muted">Your phone number is used only to reply to you and keep your conversation going. Plan pages
show classes, never your name or number, and are viewable by anyone who has the link (each link has a long
random id). Server logs record counts and event types, never your message text or your number. No
accounts, no ads, no selling data. Transfer Pal is a student hackathon project
(Merry Shipmas 2026) and is not affiliated with UT Austin.</p>
<p class="muted">Mode: {e(settings.mode)}.</p>""",
    )


def render_not_found() -> str:
    return _page(
        "Plan not found · Transfer Pal",
        """<h1>That plan isn't here</h1>
<p>The link may be mistyped, or the plan was made on an older test server that has since been reset.</p>
<p>Text Transfer Pal the UT credit you need to build a new one, or <a href="/plan/sample">see a sample plan</a>.</p>
<p><a href="/">Transfer Pal home</a></p>""",
    )
