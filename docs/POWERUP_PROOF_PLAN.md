# Power-up proof plan (Luxor, Shelled)

**Status (2026-12-12): neither power-up has run.** Transfer Pal calls no Luxor and no Shelled
service. Mock mode uses `MockLuxorBrowser` (fixtures) and a local re-solve tracker. This doc says what
the smallest *real* integration for each would be, what Steven has to sign in for, what it costs, and
what proof a judge can check.

## ⚠️ Open question for Steven first: which power-ups count?

AGENTS.md says the two power-ups are **Luxor and Shelled**. But a web search on Dec 12 found that
[merryshipmas.com](https://merryshipmas.com/) lists the two power-ups as **Shelled AI and Nebius**,
with Luxor only as a **sponsor**. Some Luma pages call Shelled AI a *challenge* (US$700) instead. The
detailed rules unlock inside the event app ([merryshipmas.com/rules](https://merryshipmas.com/rules)).

- Read the rules in the app before spending anything on Luxor.
- If Nebius really is a power-up, the "no Nebius" rule in AGENTS.md needs Steven's decision. This
  build session didn't change it.

## What the code looks like now (honest adapters)

| Piece | File | Today |
|---|---|---|
| `LuxorBrowser` protocol | `src/transfer_pal/luxor.py` | The interface ATE and schedule adapters use (`render`, `post_form`) |
| `MockLuxorBrowser` | same | Serves fixture pages. **Not Luxor.** The demo labels it "fixtures, no real sandbox" |
| `LuxorSandboxBrowser` | same | **Not wired.** Makes no network calls; raises `LuxorNotConnected`, which the adapters turn into "ATE/schedule unavailable". The earlier guessed endpoints (`/sessions`, `/goto`, `/content`, `LUXOR_API_BASE`) were removed |
| `TrackedPlanPage` | `src/transfer_pal/plan.py` | Local requirement tracker and plan page (was `ShelledPlanPage`). The guessed `PUT {SHELLED_API_BASE}/plans/{id}` call and `SHELLED_*` config were removed. Plan pages never mention Shelled |

A test (`test_no_invented_power_up_endpoints_or_config`) fails if the guessed endpoints come back.

## Luxor: minimal real integration

**What Luxor is** (public docs, not verified with an account): Luxor Agent Cloud (formerly Tenki) runs
cloud sandboxes, which are microVMs, for agents and code execution. The Python SDK is `luxor-ai` on PyPI
(it re-exports the `tenki` SDK). It reads `LUXOR_API_KEY` and creates a sandbox with
`Sandbox.create(...)`. It is not a hosted "render this URL" browser API. Sources:
[luxor-ai on PyPI](https://pypi.org/project/luxor-ai/1.11.0/),
[LuxorLabs/tenki-sdk-python](https://github.com/LuxorLabs/tenki-sdk-python),
[luxor.ai sandbox](https://luxor.ai/products/sandbox),
[ComputeSDK how-to](https://www.computesdk.com/blog/how-to-run-a-luxor-sandbox).

**Smallest real proof (one college, one fetch):**
1. Add `luxor-ai` as an optional dependency (`pip install .[luxor]`).
2. Implement `LuxorSandboxBrowser.render(url)`. Create one sandbox, run a short script inside it that
   loads the URL in a headless browser (the Dallas College schedule; it 403s plain fetches) and prints
   the HTML, read the output, then destroy the sandbox. Check every SDK call against Luxor's docs
   after signing in, and don't guess method names.
3. Return `BrowserPage` plus the **sandbox id and run time**. Store them on the plan and show them on
   the plan page: "Dallas College schedule fetched via Luxor sandbox `<id>` at 14:02 (37 s)".
4. Write the real Dallas College HTML parser against a recorded page. Commit the recording as a
   labeled snapshot so tests stay offline.
5. Keep `ATE_CACHE_TTL_HOURS` on so repeat questions don't start new sandboxes.

**Steven must:** sign in at luxor.ai, add billing, create an API key, and say yes to each paid run.
**Cost:** paid per second of sandbox time. The review notes a $100 credit after adding a card. One fetch
is a few cents; check the pricing page before the first run.
**Judge-checkable proof:** a plan page showing a real sandbox id and timestamp; the sandbox in the
Luxor dashboard with a matching id and time; a short screen recording of the text → fetch → plan
flow; the commit that adds the SDK call.

## Shelled: minimal real proof

**What Shelled AI is** (public site): "software that builds itself: one prompt in, working software
out." There's no evidence of a runtime API that hosts other apps' pages, so Transfer Pal doesn't call
one. The power-up most likely asks for **build proof**: use Shelled to build a real part of the
product.

**Smallest real proof:**
1. In Shelled, prompt it to build one self-contained part of Transfer Pal. A good fit is a "Transfer
   Pal plan viewer" that renders a plan JSON (same shape as `Plan` in `models.py`, with sample data)
   with the core tracker and progress bar.
2. Keep the share link, the prompt history and screenshots. If it's used in the product, link it
   from the landing page with an honest label ("built with Shelled AI").
3. Write the private 3-line note the rules ask for (worked / broke / wish).

**Steven must:** sign in to Shelled AI and confirm the power-up requirements in the event app.
**Cost:** unknown; check before starting.
**Judge-checkable proof:** the Shelled project link and prompt history, screenshots, the 3-line note,
and (if used) the page in the product that links to it.

## Rules that still apply

- Anything that bills needs Steven's yes first, every time.
- Mocked things stay labeled mock or sample. Never write "powered by Luxor/Shelled" until a real run
  happened and its proof (id, link) is shown next to the claim.
