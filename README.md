# Transfer Pal

> Text it the UT credit you need, and it finds the cheapest class anywhere that actually transfers.

Merry Shipmas 2026 hackathon project, **Linq "One Text Away"** track. Built for any UT Austin student
taking a class somewhere else: summer at home, or online.

```
you  > need a humanities credit for UT, fully online at Dallas College this spring, cheapest
pal  > Checking UT's transfer database and the live schedule...
pal  > ATE says these count for UT core Humanities (040) (sample data). Source: <ATE link>
       Spring 2027, online, cheapest first:
       1) ENGL 2322 British Literature I @ Dallas College: $237, online, 14 seats open → UT E 316L
       2) ENGL 2327 American Literature I @ Dallas College: $251, online, 6 seats open → UT E 316M
       3) ENGL 2332 World Literature I @ Dallas College: $262, online, 2 seats open → UT E 316N
       Reply 1-3
you  > 2
pal  > Locked in #2: ENGL 2327 ... Covers: Humanities (040). Still missing: English Composition (010), ...
pal  > Your plan (shareable, no login): http://localhost:8000/plan/t1.<signed token>
```

> **All equivalencies, sections, seats and prices in `src/transfer_pal/data/` are SAMPLE DATA**, made up
> for the demo. They are not real UT Austin transfer equivalencies. The bot always says "ATE says",
> links the source, and never invents an equivalency, a seat count or a price.

## Quick start

```bash
make test    # creates .venv with uv (Python 3.11), installs, runs pytest
make demo    # scripted 3-text conversation in mock mode, prints the transcript, exits
make chat    # interactive local chat simulator (python -m transfer_pal.cli)
make run     # uvicorn on :8000 (PORT=xxxx to change); Ctrl-C to stop. Open / for the landing page
```

The default mode is mock. It runs offline with no keys. Servers keep state in `data/transfer-pal.db`
(git-ignored). Plan links don't depend on it: each link carries its plan as a signed token, so it
opens on any server instance (see "Plan links" below). Deploy recipe (not deployed): [`DEPLOY.md`](DEPLOY.md).
What changed and when: [`CHANGELOG.md`](CHANGELOG.md).

## Architecture

```
iMessage ──Linq──> POST /webhooks/linq ─┐            python -m transfer_pal.cli (MockAdapter)
                                        v                         │
                         TransferPal bot (bot.py) <───────────────┘
                                        │
   1. LinqSandboxGuard: user texts first · 1st outbound has no link · ≤100 contacts
   2. LlmParser ── RuleBasedParser (mock/tests)  |  OpenAICompatibleParser (LLM_* env, falls back to rules)
   3. send "Checking UT's transfer database and the live schedule..."
   4. AteAdapter ── CachedAteAdapter(TTL) ─ FixtureAteAdapter (SAMPLE DATA) | LuxorAteAdapter (browser POSTs the ATE form)
   5. ScheduleAdapter per college (TCCN match)
        Dallas College ─ LuxorScheduleAdapter (site 403s plain fetch) ─ MockLuxorBrowser | LuxorSandboxBrowser (NOT WIRED)
        ACC / Collin / Lone Star ─ FixtureScheduleAdapter (mock) | Luxor (real, not wired)
        any other school ─ UT equivalent + link to its class search (no price, no seats)
   6. ranking.py: 3 cheapest open sections, one per college+course, "Reply 1-3"
   7. reply "2": confirm + covered/missing core areas, then the plan link in a 2nd message
   8. PlanPageBuilder ── TrackedPlanPage (local re-solve on section filled / ATE no-equivalent)
                          └─ LocalPlanPage: server-rendered HTML at GET /plan/{token} (no login,
                             plan encoded + HMAC-signed in the link: planlink.py)
   StateStore ── SqliteStore (servers: data/transfer-pal.db) | InMemoryStore (tests, demo, CLI)
```

| Module | Role |
|---|---|
| `linq/rules.py` | Sandbox rules, enforced on every send and receive |
| `linq/adapters.py` | `MessagingAdapter` base, `MockAdapter`, `LinqAdapter`, webhook parsing and signature check |
| `parsing.py` | `LlmParser` protocol, rule-based parser, OpenAI-compatible parser |
| `ate.py` | `AteAdapter` (fixture or Luxor), `CachedAteAdapter` (TTL), "Counts at UT?" helpers |
| `luxor.py` | `LuxorBrowser` protocol, `MockLuxorBrowser`, `LuxorSandboxBrowser` (not wired; raises `LuxorNotConnected`) |
| `schedules.py` | Per-college schedule adapters |
| `search.py`, `ranking.py` | Join ATE with sections, then rank |
| `plan.py` | `PlanPageBuilder`, `TrackedPlanPage`, `LocalPlanPage`, re-solve, core coverage, plan HTML |
| `pricing.py` | Residency tiers (in-district / out-of-district / out-of-state), SAMPLE rates |
| `limits.py`, `logs.py` | Per-contact rate limit; JSON logs with no message bodies or numbers |
| `web.py` | Landing page, sample plan, friendly 404 |
| `ui.py` | Shared CSS, page shell, footer, favicon, `sms:` link helpers (no external assets) |
| `planlink.py` | Stateless signed plan-link tokens (encode / safe decode) |
| `bot.py` | Conversation engine |
| `app.py` | FastAPI: `/`, `/healthz`, `/webhooks/linq` (deduped), `/plan/{id}`, `/plan/sample`, mock-only `/dev/*` |

### Web pages and plan links

- `/` is the landing page: tap-to-text button (shown only when a real number is configured), how it
  works, an example conversation and the sample-data note. Pure HTML + inline CSS, mobile-first.
- `/plan/t1.<token>` is a student's plan. The token is the plan itself (compact JSON, zlib,
  base64url) plus a truncated HMAC-SHA256 signature, so any instance can render it with no database.
  It never contains the chat id or phone number. Every change (pick, re-price, re-solve) texts a new
  link. Bad or tampered tokens get the friendly 404 page. Legacy `/plan/<id>` store links still work.
- `/plan/sample` is a demo plan built from the fixtures on each request.

### Things you can text

- **Find:** "need a humanities credit for UT, fully online at Dallas College this spring, cheapest".
  The college is optional; without one it searches all 4 demo colleges. "GOV 310L online" also works.
  Typos are fine ("humanites", "histroy", "govt", "dalas college").
- **Several at once:** "gov and history, online, cheapest" gives the cheapest per area. Reply "all" to add
  them all, or a number to see more choices for that one.
- **Pick:** "1", "2", "two", "the second one", "option 3".
- **Counts at UT?** "does HIST 1301 at Lone Star count at UT?" works for any school in the ATE data.
- **Already done:** "I already took gov", "took one history class", "I already took HIST 1301 at ACC"
  (checked in ATE). Counted in the tracker as self-reported.
- **Residency:** "out of district", "out of state" or "I live in Austin" re-prices (sample rates). The bot
  asks once.
- **Status:** "what's left?"

### Linq sandbox rules (enforced in code and tests)

Linq runs on the **Merry Shipmas event sandbox, which runs Dec 11 to Jan 1.** `LinqSandboxGuard` enforces:

1. **The user must text first.** Sending to a chat with no inbound message raises `UserMustTextFirst`.
2. **The first outbound message in a chat has no link.** It raises `FirstMessageHasLink`. The bot's first reply
   is always the "Checking..." ack or the help text. Links come later, and the plan link always goes in a follow-up.
3. **At most 100 contacts.** A 101st new contact is ignored (`ContactLimitExceeded`).

### Simulating re-solve

In mock mode:

- `POST /dev/plans/{id}/events` with `{"type":"section_filled","college_key":"dallas","crn":"21002"}`, or
  `{"type":"ate_no_equivalent","college_key":"dallas","course":"ENGL 2327"}`.
- In the CLI: `/fill dallas 21002` or `/noeq dallas ENGL 2327`.

The tracker drops every option the event invalidates and swaps in the cheapest valid alternative. If nothing
is left, the requirement is marked unmet. The student gets a "Heads up" text with the updated plan link.

## Sponsor integrations

**Nothing below has run against a real sponsor service yet.** Mock mode is labeled as such everywhere.

| Sponsor | Role | Today | What a real proof needs |
|---|---|---|---|
| **Linq** (track) | iMessage in and out | `MockAdapter` + CLI simulator; the webhook works locally, with dedupe and strict parsing | Sandbox sign-in; pin the payload, send endpoint and signature header (`TODO(real)` in `linq/adapters.py`); a real-phone round trip |
| **Luxor** | Run a headless browser for pages that block plain fetches (ATE form, Dallas College schedule) | **Adapter only.** `MockLuxorBrowser` serves fixtures; `LuxorSandboxBrowser` makes no calls and raises `LuxorNotConnected` | One real sandbox run via Luxor's official SDK that fetches one schedule page; show the sandbox id and time on the plan page |
| **Shelled AI** | Build proof: use Shelled to build part of the product | **Not used yet.** The plan tracker is Transfer Pal's own code (`TrackedPlanPage`) and never claims Shelled | Build one piece (e.g. a plan viewer) in Shelled; keep the link, prompt history and the 3-line note |

Details, costs and judge-checkable proof: [`docs/POWERUP_PROOF_PLAN.md`](docs/POWERUP_PROOF_PLAN.md).
Open question there: the event site lists the power-ups as Shelled AI and Nebius, with Luxor as a sponsor.
Steven should confirm in the event app.

The LLM parser is a generic, provider-agnostic adapter, not a sponsor integration. It works with any
OpenAI-compatible endpoint (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`) and is used only in real mode
when all three are set.

## Environment variables

Set these in your shell or a secret manager. Never commit them. (`.env*` is gitignored. No `.env.example`
ships, because this workspace blocks writing `.env*` files; this table replaces it.)

| Var | Purpose |
|---|---|
| `TRANSFER_PAL_MODE` | `mock` (default) or `real` |
| `TRANSFER_PAL_DATA` | `live` (default) or `sample`: with `real`, texts go over real Linq but answers come from the SAMPLE DATA fixtures (labeled as sample) |
| `PUBLIC_BASE_URL` | Base for plan links (default `http://localhost:$PORT`, PORT defaults to 8000; on Vercel `https://transfer-pal-puce.vercel.app`) |
| `PLAN_LINK_SECRET` | Optional key that signs plan links (default: derived from `LINQ_WEBHOOK_SECRET`, else `LINQ_API_KEY`; a dev key in mock mode) |
| `TRANSFER_PAL_DB` | SQLite path (default `data/transfer-pal.db`, git-ignored); `:memory:` for in-memory |
| `RATE_LIMIT_PER_10_MIN` | Inbound texts per contact per 10 min (default 20; 0 = off) |
| `MAX_TEXT_CHARS` | Longer texts get a friendly "too long" reply (default 1000) |
| `ATE_CACHE_TTL_HOURS` | ATE result cache per college (default 24; 0 = off) |
| `ATE_SOURCE_URL` | ATE link the bot cites |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Optional OpenAI-compatible parser |
| `LINQ_API_BASE`, `LINQ_API_KEY`, `LINQ_FROM_NUMBER`, `LINQ_WEBHOOK_SECRET` | Linq Partner API v3 (`https://api.linqapp.com/api/partner/v3`); the secret is the `whsec_...` webhook signing secret |
| `LUXOR_API_KEY` | Luxor (read, but the integration isn't wired yet) |

Secrets are kept out of `Settings.__repr__` and are only ever sent in `Authorization` headers.

## What needs Steven's sign-ins later

1. **Linq:** sign in to the Merry Shipmas sandbox and get the API key, sandbox number and webhook secret. Point the
   webhook at `https://<public host>/webhooks/linq`. Send, inbound parsing and Standard Webhooks signature
   checks follow the Partner API v3 docs (`linq/adapters.py`).
2. **Luxor:** confirm in the event app that Luxor is a power-up; then sign in, add billing, create a key, and
   approve one sandbox run (see `docs/POWERUP_PROOF_PLAN.md`). Then the real ATE and Dallas College parsers
   (`TODO(real)` in `luxor.py`, `ate.py`, `schedules.py`).
3. **Shelled:** sign in to Shelled AI, build one piece of the product there, keep the build proof and write
   the 3-line note. No API key is needed by this server.
4. **LLM (optional):** any OpenAI-compatible endpoint and key. Metered calls cost money, so get approval first.
5. **Public URL** for the webhook and plan links (tunnel or deploy), plus `PUBLIC_BASE_URL`.

Real mode makes billable or metered calls. Get approval before switching `TRANSFER_PAL_MODE=real`.
