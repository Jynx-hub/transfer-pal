# AGENTS.md — house rules for Transfer Pal

Read this before changing anything in this repo.

## Scope
- Merry Shipmas 2026, Linq "One Text Away" track. **Exactly 2 power-ups: Luxor (browser sandbox) and
  Shelled (plan page).** Do NOT build or label a Nebius integration. Do not present any model provider
  as a sponsor integration; the LLM adapter stays generic (`LlmParser`, OpenAI-compatible, `LLM_*` env).
- Stack: Python 3.11+, FastAPI. Package lives in `src/transfer_pal`.

## Hard rules
- Work only inside this project folder. Never touch files outside it, and never read or copy code from
  other projects on the machine.
- **Never run git commands** (the parent commits). Never push, never create GitHub repos.
- Never print, log or write secret values. Use env vars only. Do NOT create `.env` files. `.env*` is
  gitignored. Tests use fake keys only (e.g. `fake-key-for-tests`).
- No background servers that outlive your run. Tests and `make demo` must exit.
- Use uv (`~/.local/bin/uv`) and `.venv`. Run `make test` and `make demo` before you finish.
- Anything that bills (LLM calls, Luxor/Shelled/Linq real calls, cloud resources) needs Steven's
  explicit yes, every time. Mock mode is the default for a reason.

## Product rules (enforced in code and tests — keep them that way)
- Linq sandbox: the user texts first; the **first outbound message in a chat contains no link**;
  max 100 contacts. The Merry Shipmas event sandbox runs Dec 11 to Jan 1.
- First reply to a request is the ack: "Checking UT's transfer database and the live schedule..."
- The bot only repeats what ATE says ("ATE says ..." plus the source link). Never invent an equivalency.
- Fixture data is **SAMPLE DATA** and must stay labeled that way.
- Live sections, seats and prices only for the 4 demo colleges (Dallas College, ACC, Collin, Lone
  Star). Every other school gets the UT-equivalent course plus its class-search link. Never invent
  availability or price.
- Options: the 3 cheapest, formatted "1) ... 2) ... 3) ... Reply 1-3". After a pick: confirm, list covered
  and missing core areas, then send the plan link in a separate follow-up message.
- Real integration points carry `TODO(real)` markers. Keep them greppable.
