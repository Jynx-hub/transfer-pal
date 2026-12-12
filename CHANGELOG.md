# Changelog

Every shipped change, dated. Within a day, entries are in shipping order (each is one commit; see
`git log`). Judges: progress is measured from the declared starting point below.

## Starting point (declared prior work)

Commit `db25db9` (Dec 12 2026, build day 1). Everything here existed **before** the entries below and
should not count as progress made during the week:

- Python/FastAPI scaffold (`9b112e3`): conversation engine (find, counts-at-UT, pick 1-3, status),
  rule-based parser, optional OpenAI-compatible parser, Linq sandbox guard, `MockAdapter`, a
  `LinqAdapter` with placeholder endpoints, `MockLuxorBrowser`, a local re-solve tracker, a
  server-rendered plan page, SAMPLE DATA fixtures for 7 colleges, CLI and scripted demo. 65 tests.
- Review fixes `489cd98`, `e5394e7`, `acadd98` (two-course core areas, double-tap race, "0"/"10"
  picks, honest mock plan label) and the review report `6e9b9bd` (`docs/REVIEW.md`). 72 tests.
- Nothing talks to a real service: no live URL, no real phone number, no real user.

## 2026-12-12

### Public landing page, `/healthz`, sample plan, friendly 404
- `GET /` is a real landing page: what Transfer Pal is, how to text it (the number shows only once a
  real Linq number is configured; mock mode says plainly that it isn't live), example texts, a 3-text
  transcript, a "sample data" notice, a privacy note and a link to the sample plan.
- `GET /plan/sample` renders a demo plan built from the fixtures on each request, labeled as sample.
- `GET /healthz` returns `{ok, mode, version}` after a store round trip.
- Unknown plan links get an HTML 404 page instead of raw JSON (review B7, partly).
- API docs (`/docs`, `/openapi.json`) are hidden outside mock mode.
- Tests: `tests/test_web.py` (+6).

### Deploy recipe (nothing deployed)
- `Dockerfile` (Python 3.11 slim, non-root user, SQLite on a `/data` volume, `/healthz` health
  check, mock mode by default) and `.dockerignore`.
- `DEPLOY.md`: what the app needs, local build/run, env var **names only**, approval-gated steps,
  rollback.
- Tests: `tests/test_deploy.py` (+3) keep the documented env vars in sync with `config.py` and check
  that no secret values are in the recipe.

### Typo tolerance in the rule parser
- Core areas: misspelled single-word keywords of 5+ letters match by similarity ("humanites",
  "humanties", "histroy", "goverment", "pyschology", "calclus"). Exact matches still win; a small
  stoplist keeps real words like "waiting" from turning into "writing".
- New keywords: "govt", "hist". New college alias: "lonestar".
- Colleges: typo matching on aliases ("dalas college", "colin", "austin comunity college"). Every
  alias word must be close and short words must match exactly, so "any community college", "Blinn
  College", "Austin College" and "Dallas Baptist University" are not mistaken for demo colleges.
- HELP now lists the core areas you can ask for (review: "I need a class" got no hint).
- Tests: `tests/test_typos.py` (+18).

### Number words and pick phrases
- Picks accept "two", "the second one", "2nd", "option 3", "#2 please", "I'll take number 1",
  "the last one". A pick must be a bare pick (only filler words around one number), so "need 2
  history classes" is still a new request.
- With a list open, text that doesn't parse gets "Reply 1-3 to pick from my list, or text a new
  request." instead of the generic intro.
- A second pick after the list closed (double tap) gets "You already picked from that list…"
  instead of "Tell me which UT credit you need first".
- Tests: `tests/test_picks.py` (+29).

### Webhook idempotency (review B6)
- `parse_linq_webhook` now extracts a message id (`message_id`, `message.id`, `guid`, `id`, or the
  event's top-level `id`). The exact Linq field is still `TODO(real)`.
- `StateStore.claim_message` records each id once (atomic `INSERT OR IGNORE` in SQLite, locked set
  in memory). A replayed webhook returns `{"ok": true, "duplicate": true}` and sends nothing.
- Tests: `tests/test_dedupe.py` (+5), including a restart and an 8-thread replay race.

### Inbound text length cap (review B9)
- Texts over `MAX_TEXT_CHARS` (default 1000) get a friendly "That's a long one! Keep it under …"
  reply with an example, and are never parsed, so a wall of text can't reach a metered LLM parser.
- Tests: `tests/test_limits.py` (+2).

### Port-aware plan links (review B10)
- With no `PUBLIC_BASE_URL`, plan links use `http://localhost:$PORT`, so `make run PORT=9000` links
  to :9000 (the Makefile now passes `PORT` through). `PUBLIC_BASE_URL` always wins; a bare host
  like `pal.example.com` becomes `https://pal.example.com`.
- Tests: +1 in `tests/test_limits.py`.

### Persistent default store (review B7)
- A server started from the environment (`make run`, uvicorn, Docker) now defaults to SQLite at
  `data/transfer-pal.db` (git-ignored with an anchored `/data/` so the package fixtures stay tracked;
  parent dirs are created). `TRANSFER_PAL_DB=:memory:` opts out. Tests, demo and CLI stay in memory.
- Verified live on :8123: made a plan over the webhook, restarted uvicorn, and the plan link still
  returned 200; the dedupe table survived too.
- Tests: +3 in `tests/test_dedupe.py` (restart over HTTP, defaults, `.gitignore`).

### Strict webhook field types (review B8)
- `parse_linq_webhook` ignores payloads whose `from`, `chat_id` or `text` aren't non-empty strings
  (an integer chat id is accepted), and over-long sender or chat ids. A list `from` no longer burns
  one of the 100 sandbox contact slots, and a dict `text` is no longer parsed as `"{'a': 1}"`.
- Tests: +2 in `tests/test_dedupe.py`.

### Honest "nothing found" wording for schools without a schedule (review B11)
- "need gov credit at nova" now says "ATE has no row at Northern Virginia Community College that
  covers UT core … in my data (sample data), so I won't guess" instead of "…with open seats…",
  which implied a schedule we don't have. Live colleges keep the seat wording.
- Tests: +2 in `tests/test_picks.py`.

### Multi-requirement asks as one plan (TASKS Day 5)
- "gov and history, online, cheapest" now finds the cheapest option for **each** area and offers
  them together: `1) American & Texas Government (070): GOVT 2305 … $189 … 2) U.S. History (060): …
  Reply "all" to add both to your plan, or 1-2 to see more choices for that one.`
- "all" / "both" / "yes" / "lock them in" adds every row to one plan (each row keeps its
  alternatives, so re-solve still works). A number opens the normal 1-3 list for that one area.
- Areas with nothing open are listed as "nothing with open seats in my data", never invented.
- The parser finds every named core area in order of appearance (longest keywords masked first, so
  "art history" stays one area). A specific UT course still wins over area keywords.
- Plan-building code is shared between single picks and bundles (`_plan_for`, `_save_requirements`).
- Tests: `tests/test_multi.py` (+21).

### "I already took X / I have Y" in the core tracker (TASKS Day 5)
- "I already took gov", "took one history class", "i have humanities done", "I took GOV 310L" and
  "I already took HIST 1301 at ACC" (looked up in ATE, counted only if ATE says it's equivalent)
  mark core areas as done. "I have to take…" and "still need…" stay searches.
- Plans gain `completed_courses` (UT courses) and `completed_areas` (area → courses done). Coverage
  counts them with planned picks, without double-counting the same UT course.
- Every reply says it's self-reported: "marked as done (you told me; I don't check transcripts)".
  An open 1-3 list stays open.
- Tests: `tests/test_took.py` (+17).

### Residency-aware pricing with one follow-up question (TASKS Day 5)
- The first priced list in a chat ends with one question: "Prices are in-district (sample rates).
  Live outside the district? Text "out of district", "out of state" or "I live in Austin" and I'll
  re-price." It's asked once per chat, and never for schools with no live price.
- Answers: "out of district", "out of state", "in district", or "I live in <city>" (in-district for
  that college, out-of-district elsewhere). Residency can also ride along with an ask ("humanities
  online, out of state").
- Answering re-prices and re-ranks an open list or bundle and re-prices the plan's rows and
  alternatives. Non-in-district prices are labeled ("$339 out-of-district").
- New `pricing.py`. Per-credit rates and district cities in `colleges.json` are SAMPLE DATA.
  Options keep `base_price_usd` so re-pricing never compounds; unpriced options stay unpriced.
- Tests: `tests/test_residency.py` (+17).

### Plan page polish (TASKS Day 4 polish item, done in mock mode)
- Mobile layout: below 640px each plan row becomes a labeled card (checked in headless Chrome at
  500px, its minimum width, and at 1200px).
- UT core tracker: "N of 8 core areas covered · X of 10 core courses done or planned" plus a
  progress bar (green = done, you said; blue = planned here) and a card per area with its state
  ("covered: 1 done (you said)", "1/2: 1 planned", "missing").
- "Copy link" button (clipboard API; shows the URL if copying fails).
- Honest labels: every price says its residency tier and "sample rate"; self-reported areas carry
  "It doesn't check transcripts"; an empty plan says what to text.
- Only `http(s)` links are clickable; anything else (e.g. a scraped `javascript:` URL) becomes `#`
  (review: hrefs were escaped but not scheme-checked).
- The landing page lists the new texts (multi-ask, "I already took…", "I live in Austin").
- Tests: `tests/test_plan_page.py` (+5).

### Per-contact rate limit (TASKS Day 6)
- New `limits.RateLimiter`: sliding 10-minute window per contact, `RATE_LIMIT_PER_10_MIN` (default
  20, 0 = off). The first text over the limit gets one "You're texting faster than I can look things
  up…" reply; the rest are dropped silently and never reach the parser (or a metered model).
  Inbound texts still count for the Linq sandbox rules.
- Tests: `tests/test_rate_limit.py` (+3).

### Structured logs with no message bodies (TASKS Day 6)
- New `logs.py`: one JSON line per event (`inbound`, `outbound`, `webhook_duplicate`,
  `webhook_ignored`, `text_too_long`, `rate_limited`, `contact_limit_reached`, `ate_lookup_failed`,
  `schedule_failed`, `llm_parse_failed`) with counts and kinds only.
- Chats are logged as `chat_ref`, an HMAC with a per-process random key, so a phone number can't be
  recovered by hashing every number. The old `LinqAdapter` log line that printed the raw chat id is
  gone. Exceptions log their type, not their message.
- The landing page privacy note now says logs never contain message text or numbers.
- Tests: `tests/test_logs.py` (+5), including a full webhook conversation whose logs are searched
  for the message text and the phone number.

### ATE result cache with a TTL (TASKS Day 2 cache item, mock source)
- New `CachedAteAdapter` wraps any `AteAdapter` (fixture today, Luxor later) with a per-institution
  cache in the state store (SQLite table `cache`, so it survives restarts). `ATE_CACHE_TTL_HOURS`
  (default 24, 0 = off). Failures are never cached. Hit/miss counters for tests.
- Tests: `tests/test_ate_cache.py` (+5).

### Power-up honesty: no invented Luxor/Shelled endpoints
- `LuxorSandboxBrowser` no longer calls guessed endpoints (`/sessions`, `/goto`, `/content`,
  `LUXOR_API_BASE`). It makes no network calls and raises `LuxorNotConnected`, which the ATE and
  schedule adapters report as "unavailable". Its docstring says what a real version needs.
- `ShelledPlanPage` → `TrackedPlanPage` (a local tracker). The guessed `PUT /plans/{id}` call, the
  `SHELLED_*` config and the "powered by Shelled" badge are gone; plan pages never name a sponsor.
- Demo and CLI wording: "MockLuxorBrowser calls (fixtures, no real sandbox)", "local re-solve".
- New `docs/POWERUP_PROOF_PLAN.md`: the minimal real integration for each, what Steven must sign in
  for, cost, and the proof judges can check. It flags an open question: the event site lists the
  power-ups as Shelled AI and Nebius, with Luxor as a sponsor.
- README sponsor table, env table and TASKS Day 2/4 rewritten to match. `TODO(real)` markers: 18 → 11.
- Tests: rewritten Luxor/tracker tests plus a guard that fails if the guessed endpoints return
  (net +2).

### Docs and v0.2.0
- Version 0.2.0 (still mock mode / sample data). README updated (things you can text, env vars,
  sponsor table, storage), TASKS.md items finished today checked off (sign-in/key items left
  unchecked), `docs/REVIEW.md` gains a "Fixed since review" section.
- Totals since the starting point: 18 commits of features/fixes, tests 72 → 218.

### Real Linq texting (Partner API v3) and hybrid sample-data mode
- Webhook signatures follow Standard Webhooks (`webhook-id`/`webhook-timestamp`/`webhook-signature`,
  `whsec_` key, 5-minute timestamp tolerance). Legacy hex `X-Webhook-Signature`/`X-Linq-Signature`
  is accepted only when no `webhook-signature` header is sent.
- `LinqAdapter` sends `POST /chats/{chat_id}/messages` with `{"message": {"parts": [...]}}` (no `from`).
- `parse_linq_webhook` reads `event_type` and both webhook versions (2026-02-03, 2025-01-01); it ignores
  `message.sent`/delivered/read/failed, reactions, outbound messages and our own sends. Dedupe id:
  message id, then `event_id`.
- `TRANSFER_PAL_DATA=sample` with `TRANSFER_PAL_MODE=real`: real Linq messaging over the SAMPLE DATA
  fixtures; plan pages keep the sample badge.
- Tests: `tests/test_linq_webhook.py` (+17).

### Stateless plan links, landing page and plan page redesign
- Plan links carry the plan as a signed token (`/plan/t1.<zlib+base64url JSON>.<HMAC-SHA256/128>`,
  `planlink.py`), so they open on any Vercel instance instead of 404ing when another instance's
  `/tmp` database doesn't have the plan. No chat id or phone number in the token; tampered, forged,
  oversized or zlib-bomb tokens get the 404 page. A 3-class link is about 640 characters. Key:
  `PLAN_LINK_SECRET`, else derived from the Linq webhook secret / API key. Old store ids still open.
- On Vercel without `PUBLIC_BASE_URL`, links use `https://transfer-pal-puce.vercel.app`, never the
  `VERCEL_URL` alias.
- New shared look (`ui.py`): landing page with a tap-to-text `sms:` button (prefilled text, Android
  `?body=` switch, copy button for computers), 3 steps, an iMessage-style example, condensed privacy
  notes, meta/OG tags and an inline favicon (`/favicon.ico` returns 204). The internal mode line is gone.
- Plan page is one card per class (UT credit + core area, cost with tier, seats, CRN, numbered next
  steps), a summary strip (classes, estimated total, core areas), Share / Copy link, an optional
  "Text Transfer Pal" button, and the tracker details folded into `<details>`. All pages share the
  credits footer "Built for Merry Shipmas · Linq · Shelled · Luxor" (credits only; no page claims a
  sponsor ran anything).
- Branded HTML 404 for unknown pages; API paths keep JSON errors.
- A bare "2" with no open list now explains and gives an example text.
- Tests: new `tests/test_planlink.py`, updated web/plan page/link tests.
