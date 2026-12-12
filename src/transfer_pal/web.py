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
from . import ui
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




PREFILL = EXAMPLES[0]

LANDING_CSS = """
.hero{display:grid;gap:40px;align-items:center;padding:24px 0 56px}
.hero h1{font-size:clamp(2.1rem,6vw,3.4rem);margin:16px 0 14px;max-width:14ch}
.lede{font-size:1.15rem;color:var(--muted);max-width:34ch}
.cta{margin-top:28px;display:flex;flex-direction:column;gap:12px;align-items:flex-start}
.cta .btn-primary{font-size:1.1rem;padding:14px 28px;border-radius:16px}
.num{font-size:1.05rem;font-weight:600;font-variant-numeric:tabular-nums}
.copyrow{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
#copystatus{min-height:1.4em}
.phone{max-width:360px;width:100%;margin:0 auto;background:var(--card);border:1px solid var(--line);border-radius:36px;
box-shadow:var(--shadow);padding:18px 14px 22px}
.phone-head{text-align:center;font-size:.8rem;color:var(--muted);padding-bottom:12px;border-bottom:1px solid var(--line);margin-bottom:12px}
.phone-head strong{display:block;color:var(--ink);font-size:.95rem}
.msgs{display:flex;flex-direction:column;gap:6px;font-size:.92rem;line-height:1.4}
.b{max-width:80%;padding:8px 13px;border-radius:18px}
.b.me{align-self:flex-end;background:#0a84ff;color:#fff;border-bottom-right-radius:6px}
.b.pal{align-self:flex-start;background:var(--grey-bubble);color:var(--ink);border-bottom-left-radius:6px}
.b.pal a{color:var(--accent-ink);font-weight:600}
.b ol{margin:4px 0 0;padding-left:18px}
.section{padding:48px 0}
.section h2{margin-bottom:22px}
.steps{list-style:none;margin:0;padding:0;display:grid;gap:16px;counter-reset:step}
.steps li{counter-increment:step}
.steps .card{height:100%}
.steps h3{font-size:1.1rem;margin:12px 0 6px}
.steps .n{display:inline-flex;width:36px;height:36px;border-radius:12px;background:var(--accent-soft);color:var(--accent-ink);
align-items:center;justify-content:center;font-weight:700}
.chips{list-style:none;margin:0 0 22px;padding:0;display:flex;flex-wrap:wrap;gap:10px}
.chips li{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:8px 14px;font-size:.95rem}
.notes{margin:14px 0 18px;padding-left:20px;color:var(--muted)}
.notes li{margin:4px 0}
@media (min-width:860px){.hero{grid-template-columns:1.1fr .9fr;padding:48px 0 72px}.steps{grid-template-columns:repeat(3,1fr)}}
"""

LANDING_JS = """
(function () {
  var a = document.getElementById('textit');
  if (a && /android/i.test(navigator.userAgent)) { a.href = a.href.replace('&body=', '?body='); }
  var c = document.getElementById('copytext'), s = document.getElementById('copystatus');
  if (!c) { return; }
  c.addEventListener('click', function () {
    var t = c.getAttribute('data-text');
    function done(ok) { s.textContent = ok ? 'Copied. Paste it into a text from your phone.' : "Copy didn't work. Text this: " + t; }
    if (navigator.clipboard) { navigator.clipboard.writeText(t).then(function () { done(true); }, function () { done(false); }); }
    else { done(false); }
  });
})();
"""

STEPS = [
    ("Text what you need", "A UT core area or course, plus \u201conline\u201d or a college if you care."),
    ("Get 3 cheapest options", "It checks transfer data and class schedules, then texts back the 3 cheapest."),
    ("Reply 1, 2 or 3", "Pick one and you get a link to your plan, with your UT core tracked."),
]


def _cta(settings: Settings) -> str:
    e = html.escape
    if settings.linq_from_number and not settings.is_mock:
        number = settings.linq_from_number
        return f"""<div class="cta">
<a id="textit" class="btn btn-primary" href="{e(ui.sms_href(number, PREFILL))}">Text it now</a>
<p class="num">{e(ui.format_us_number(number))}</p>
<div class="copyrow"><button id="copytext" class="btn btn-ghost" type="button" data-text="{e(PREFILL)}">Copy the text</button>
<span class="muted small">On a computer? Text it from your phone.</span></div>
<p id="copystatus" class="muted small" role="status"></p>
</div>"""
    return """<div class="cta">
<span class="btn btn-primary" aria-disabled="true" role="link">Number not live yet</span>
<p class="muted small">The texting number isn't live yet on this server. You can still look at the sample plan.</p>
</div>"""


def _conversation() -> str:
    e = html.escape
    return f"""<div class="phone" aria-label="Example text conversation">
<div class="phone-head"><strong>Transfer Pal</strong>iMessage</div>
<div class="msgs">
<div class="b me">{e(PREFILL)}</div>
<div class="b pal">Checking UT's transfer data and the live schedule...</div>
<div class="b pal">These count for UT Humanities (040), sample data:<ol>
<li>ENGL 2322 &middot; $237</li><li>ENGL 2327 &middot; $251</li><li>ENGL 2332 &middot; $262</li></ol>Reply 1-3</div>
<div class="b me">2</div>
<div class="b pal">Locked in #2: ENGL 2327 at Dallas College. Your plan: <a href="/plan/{SAMPLE_PLAN_ID}">sample plan</a></div>
</div></div>"""


def render_landing(settings: Settings) -> str:
    e = html.escape
    steps = "".join(
        f'<li><div class="card"><span class="n">{i}</span><h3>{e(title)}</h3><p class="muted">{e(text)}</p></div></li>'
        for i, (title, text) in enumerate(STEPS, 1)
    )
    chips = "".join(f"<li>{e(x)}</li>" for x in EXAMPLES)
    body = f"""<div class="wrap">{ui.topbar()}
<main>
<section class="hero">
<div><span class="pill">Merry Shipmas</span>
<h1>Text one number, get your transfer plan</h1>
<p class="lede">UT Austin core classes you can take cheaper somewhere else, that actually transfer.</p>
{_cta(settings)}</div>
{_conversation()}
</section>
<section class="section" aria-labelledby="how"><h2 id="how">How it works</h2><ol class="steps">{steps}</ol></section>
<section class="section" aria-labelledby="try"><h2 id="try">Things you can text</h2>
<ul class="chips">{chips}</ul>
<p class="sample"><strong>Sample data.</strong> This demo uses sample data, not real UT equivalencies. Prices, seats
and sections are made up. Always confirm in ATE before you enroll.</p>
<ul class="notes small">
<li>Your number is used only to reply to you. Plan pages never show your name or number.</li>
<li>Logs record counts only, never your message text.</li>
<li>A student hackathon project, not affiliated with UT Austin.</li>
</ul>
<a class="btn btn-ghost" href="/plan/{SAMPLE_PLAN_ID}">See a sample plan</a>
</section>
</main>
{ui.footer()}</div>"""
    return ui.page(
        "Transfer Pal: text one number, get your transfer plan",
        body,
        description="Text Transfer Pal the UT Austin core class you need. It finds the 3 cheapest classes elsewhere that transfer.",
        css=LANDING_CSS,
        script=LANDING_JS,
        og=True,
    )


NOT_FOUND_CSS = """
.nf{padding:40px 0;text-align:center}
.nf h1{font-size:clamp(1.8rem,5vw,2.4rem);margin:18px 0 12px}
.nf p{margin:0 auto 10px;max-width:36ch}
.nf .actions{display:flex;flex-wrap:wrap;gap:12px;justify-content:center;margin-top:24px}
"""


def render_not_found(title: str = "That plan isn't here", lead: str = "") -> str:
    lead = lead or "The link may be mistyped, or it was cut off when it was copied."
    e = html.escape
    body = f"""<div class="wrap narrow">{ui.topbar()}
<main class="nf card">
<span class="pill">404</span>
<h1>{e(title, quote=False)}</h1>
<p class="muted">{e(lead, quote=False)}</p>
<p class="muted">Text Transfer Pal the UT credit you need to build a new one.</p>
<div class="actions"><a class="btn btn-primary" href="/plan/{SAMPLE_PLAN_ID}">See a sample plan</a>
<a class="btn btn-ghost" href="/">Transfer Pal home</a></div>
</main>
{ui.footer()}</div>"""
    return ui.page(f"{title} · Transfer Pal", body, css=NOT_FOUND_CSS, noindex=True)
