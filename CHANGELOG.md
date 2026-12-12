# Changelog

Every shipped change, dated, newest first. Judges: progress is measured from the declared starting
point below.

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
