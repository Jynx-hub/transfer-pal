# TASKS — 7-day Merry Shipmas week

Status (Dec 12, v0.2.0): mock mode works end to end (`make demo`); 218 tests pass. What changed since the
starting point is in `CHANGELOG.md`. Find the real integration points with `grep -rn "TODO(real)" src`.
Items that need Steven's sign-in or keys stay unchecked.

## Day 1 — Linq live
- [ ] Steven signs in to the Linq Merry Shipmas sandbox (runs Dec 11 to Jan 1). Get the API key, number and webhook secret.
- [ ] Expose `/webhooks/linq` publicly (tunnel or deploy) and set `PUBLIC_BASE_URL`.
- [ ] Pin `parse_linq_webhook` and `LinqAdapter._deliver` to the documented payloads and confirm the signature header.
- [ ] Real-phone test: text first, check the first reply has no link, check the plan link arrives as the 2nd message.

## Day 2 — Luxor: ATE
- [ ] Confirm in the event app that Luxor is a power-up (the site lists Shelled AI + Nebius; see `docs/POWERUP_PROOF_PLAN.md`).
- [ ] Get a Luxor key and implement `LuxorSandboxBrowser` with Luxor's official SDK (one sandbox run per fetch; show the sandbox id on the plan page).
- [ ] Drive the real ATE form (institution search, then course list) and write the ATE results HTML parser in `LuxorAteAdapter`.
- [x] Cache ATE results per institution (SQLite, with a TTL) so repeat questions don't re-render. (Dec 12: `CachedAteAdapter`, mock source; real ATE source still Day 2)
- [ ] Verify `DEFAULT_ATE_SOURCE_URL` and deep-link to the institution's page when possible.

## Day 3 — Luxor: schedules
- [ ] Dallas College schedule parser via Luxor (403 to plain fetch). Get real price inputs (tuition and fees per credit, in-district vs out-of-district).
- [ ] ACC, Collin and Lone Star parsers. Check whether any expose a plain JSON or CSV feed that doesn't need the browser.
- [ ] Verify every `class_search_url` in `data/colleges.json`.
- [ ] Replace the SAMPLE DATA fixtures with recorded real pages (labeled as recorded snapshots) for offline tests.

## Day 4 — Shelled
- [ ] Sign in to Shelled AI and build one piece of the product there (build proof + private 3-line note). No runtime API: `TrackedPlanPage` stays local.
- [ ] Trigger re-solves from real signals: poll the chosen sections' seats (Luxor) and re-check ATE nightly.
- [x] Plan page polish: mobile layout, core-tracker progress bar, "copy link" button. (Dec 12)

## Day 5 — Parsing and conversation
- [ ] Optional LLM parser in real mode (needs approval: metered). Eval set of ~50 real student phrasings compared with the rule parser.
- [x] Multi-requirement asks ("gov and history, online, cheapest") as one plan with several rows. (Dec 12)
- [x] "I already took X" so the coverage tracker knows completed core areas. (Dec 12, self-reported)
- [x] Residency-aware pricing (in-district vs out-of-district) by asking one follow-up question. (Dec 12, sample rates)

## Day 6 — Hardening
- [x] Rate limits per contact; idempotency on webhook retries (dedupe by Linq message id). (Dec 12; the real Linq id field is still `TODO(real)`)
- [x] Protect `/dev/*` (already mock-only); add structured logs with no message bodies or secrets. (Dec 12)
- [ ] Deploy (single small instance plus SQLite volume). Cost check before creating anything. Recipe ready: `Dockerfile` + `DEPLOY.md` (Dec 12), nothing deployed.

## Day 7 — Demo and submit
- [ ] Record the 3-text demo on a real phone, with the section-filled re-solve live.
- [ ] README screenshots and the sponsor table, final `make test` / `make demo`, then submit.
- [ ] Recheck that only Luxor and Shelled are labeled as power-ups (no Nebius).
