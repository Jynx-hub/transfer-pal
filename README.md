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
pal  > Your plan (shareable, no login): http://localhost:8000/plan/<id>
```

> **All equivalencies, sections, seats and prices in `src/transfer_pal/data/` are SAMPLE DATA**, made up
> for the demo. They are not real UT Austin transfer equivalencies. The bot always says "ATE says",
> links the source, and never invents an equivalency, a seat count or a price.

## Quick start

```bash
make test    # creates .venv with uv (Python 3.11), installs, runs pytest
make demo    # scripted 3-text conversation in mock mode, prints the transcript, exits
make chat    # interactive local chat simulator (python -m transfer_pal.cli)
make run     # uvicorn on :8000 (PORT=xxxx to change); Ctrl-C to stop
```

The default mode is mock. It runs offline with no keys.

## Architecture

```
iMessage ──Linq──> POST /webhooks/linq ─┐            python -m transfer_pal.cli (MockAdapter)
                                        v                         │
                         TransferPal bot (bot.py) <───────────────┘
                                        │
   1. LinqSandboxGuard: user texts first · 1st outbound has no link · ≤100 contacts
   2. LlmParser ── RuleBasedParser (mock/tests)  |  OpenAICompatibleParser (LLM_* env, falls back to rules)
   3. send "Checking UT's transfer database and the live schedule..."
   4. AteAdapter ── FixtureAteAdapter (SAMPLE DATA)  |  LuxorAteAdapter (Luxor browser POSTs the ATE form)
   5. ScheduleAdapter per college (TCCN match)
        Dallas College ─ LuxorScheduleAdapter (site 403s plain fetch) ─ MockLuxorBrowser | LuxorSandboxBrowser
        ACC / Collin / Lone Star ─ FixtureScheduleAdapter (mock) | Luxor (real)
        any other school ─ UT equivalent + link to its class search (no price, no seats)
   6. ranking.py: 3 cheapest open sections, one per college+course, "Reply 1-3"
   7. reply "2": confirm + covered/missing core areas, then the plan link in a 2nd message
   8. PlanPageBuilder ── ShelledPlanPage (re-solve on section filled / ATE no-equivalent)
                          └─ LocalPlanPage: server-rendered HTML at GET /plan/{id} (no login)
   StateStore ── InMemoryStore (default) | SqliteStore (TRANSFER_PAL_DB=path.db)
```

| Module | Role |
|---|---|
| `linq/rules.py` | Sandbox rules, enforced on every send and receive |
| `linq/adapters.py` | `MessagingAdapter` base, `MockAdapter`, `LinqAdapter`, webhook parsing and signature check |
| `parsing.py` | `LlmParser` protocol, rule-based parser, OpenAI-compatible parser |
| `ate.py` | `AteAdapter` (fixture or Luxor), "Counts at UT?" helpers |
| `luxor.py` | `LuxorBrowser` protocol, `MockLuxorBrowser`, `LuxorSandboxBrowser` (real) |
| `schedules.py` | Per-college schedule adapters |
| `search.py`, `ranking.py` | Join ATE with sections, then rank |
| `plan.py` | `PlanPageBuilder`, `ShelledPlanPage`, `LocalPlanPage`, re-solve, core coverage |
| `bot.py` | Conversation engine |
| `app.py` | FastAPI: `/webhooks/linq`, `/plan/{id}`, `/health`, mock-only `/dev/*` |

### Things you can text

- **Find:** "need a humanities credit for UT, fully online at Dallas College this spring, cheapest".
  The college is optional; without one it searches all 4 demo colleges. "GOV 310L in person at ACC" also works.
- **Pick:** "1", "2" or "3".
- **Counts at UT?** "does HIST 1301 at Lone Star count at UT?" works for any school in the ATE data.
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

## Sponsor integrations (Merry Shipmas: 2 power-ups)

| Sponsor | Role | Mock (default) | Real |
|---|---|---|---|
| **Linq** (track) | iMessage in and out | `MockAdapter` + CLI simulator; webhook works locally | `LinqAdapter` sends via `LINQ_API_BASE`; webhook HMAC check with `LINQ_WEBHOOK_SECRET`. Endpoint and payload shapes are `TODO(real)` |
| **Luxor** (power-up 1) | Sandbox browser that POSTs the ATE form and renders college schedules (Dallas College 403s plain fetch) | `MockLuxorBrowser` serves fixture pages; the Dallas College schedule goes through it in the demo | `LuxorSandboxBrowser` (`LUXOR_API_BASE`, `LUXOR_API_KEY`). Session API calls and the real HTML parsers are `TODO(real)` |
| **Shelled** (power-up 2) | Stateful requirement tracker and plan page that re-solves when a section fills or ATE says no equivalent | Re-solve runs locally; page served at `/plan/{id}` | `ShelledPlanPage._publish_to_shelled` (`SHELLED_API_BASE`, `SHELLED_API_KEY`) is `TODO(real)` |

The LLM parser is a generic, provider-agnostic adapter, not a sponsor integration. It works with any
OpenAI-compatible endpoint (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`) and is used only in real mode
when all three are set.

## Environment variables

Set these in your shell or a secret manager. Never commit them. (`.env*` is gitignored. No `.env.example`
ships, because this workspace blocks writing `.env*` files; this table replaces it.)

| Var | Purpose |
|---|---|
| `TRANSFER_PAL_MODE` | `mock` (default) or `real` |
| `PUBLIC_BASE_URL` | Base for plan links (default `http://localhost:8000`) |
| `TRANSFER_PAL_DB` | SQLite path; empty or `:memory:` means in-memory |
| `ATE_SOURCE_URL` | ATE link the bot cites |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Optional OpenAI-compatible parser |
| `LINQ_API_BASE`, `LINQ_API_KEY`, `LINQ_FROM_NUMBER`, `LINQ_WEBHOOK_SECRET` | Linq |
| `LUXOR_API_BASE`, `LUXOR_API_KEY` | Luxor power-up |
| `SHELLED_API_BASE`, `SHELLED_API_KEY` | Shelled power-up |

Secrets are kept out of `Settings.__repr__` and are only ever sent in `Authorization` headers.

## What needs Steven's sign-ins later

1. **Linq:** sign in to the Merry Shipmas sandbox and get the API key, sandbox number and webhook secret. Point the
   webhook at `https://<public host>/webhooks/linq`. Confirm the send endpoint, payload shape and signature
   header (all marked `TODO(real)` in `linq/adapters.py`).
2. **Luxor:** create an API key and confirm the session, navigate and content endpoints. Then write the real ATE
   and Dallas College HTML parsers (`TODO(real)` in `luxor.py`, `ate.py`, `schedules.py`).
3. **Shelled:** create an API key and confirm the publish/update call (`TODO(real)` in `plan.py`).
4. **LLM (optional):** any OpenAI-compatible endpoint and key. Metered calls cost money, so get approval first.
5. **Public URL** for the webhook and plan links (tunnel or deploy), plus `PUBLIC_BASE_URL`.

Real mode makes billable or metered calls. Get approval before switching `TRANSFER_PAL_MODE=real`.
