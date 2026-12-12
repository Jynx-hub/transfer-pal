# Deploying Transfer Pal

Nothing has been deployed yet. This is the recipe for when Steven picks a host and approves the cost.
**Creating a host, a volume or a domain costs money: get Steven's OK first, every time.**

## What it needs

- One small container (the app is a single FastAPI process; 256-512 MB RAM is plenty).
- One persistent volume mounted at `/data` so SQLite (chats, plans, dedupe ids) survives redeploys.
  Without it, every redeploy breaks old plan links.
- A public HTTPS URL. The Linq webhook and the plan links both use it.

## Build and run locally

```bash
docker build -t transfer-pal .
docker run --rm -p 8123:8000 -v transfer-pal-data:/data transfer-pal
curl -s localhost:8123/healthz      # {"ok": true, "mode": "mock", ...}
```

Without Docker: `make run PORT=8123` (plan links follow the port unless `PUBLIC_BASE_URL` is set).

## Environment variables (names only; values go in the host's secret manager, never in git)

| Var | Needed for | Notes |
|---|---|---|
| `PORT` | always | The container listens here (default 8000) |
| `TRANSFER_PAL_MODE` | always | `mock` (default) or `real`. Real mode makes billable calls: ask first |
| `TRANSFER_PAL_DATA` | optional | `live` (default) or `sample`. `real` + `sample` = real Linq texting over the SAMPLE DATA fixtures (no Luxor) |
| `TRANSFER_PAL_DB` | always | `/data/transfer-pal.db` in the image; `data/transfer-pal.db` locally; `:memory:` to opt out |
| `PUBLIC_BASE_URL` | always on a host | The host's HTTPS URL, used in plan links. Unset: `http://localhost:$PORT` |
| `ATE_SOURCE_URL` | optional | The ATE link the bot cites |
| `LINQ_API_BASE`, `LINQ_API_KEY`, `LINQ_FROM_NUMBER`, `LINQ_WEBHOOK_SECRET` | real mode | From the Linq Merry Shipmas sandbox (`LINQ_API_BASE=https://api.linqapp.com/api/partner/v3`, secret is `whsec_...`). The webhook refuses unsigned posts in real mode |
| `LUXOR_API_KEY` | Luxor proof only | Read but unused until the adapter is wired; see `docs/POWERUP_PROOF_PLAN.md` |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | optional | Metered; off unless all three are set and approved |
| `RATE_LIMIT_PER_10_MIN` | optional | Inbound texts per contact per 10 minutes (default 20; 0 = off) |
| `ATE_CACHE_TTL_HOURS` | optional | How long ATE results per college are reused (default 24; 0 = off) |
| `MAX_TEXT_CHARS` | optional | Longer texts get a friendly "too long" reply (default 1000) |

## Steps (once approved)

1. Pick a host that runs a Dockerfile with a volume (any small container host works). Do a cost
   check first and get Steven's yes.
2. Create the app from this repo's `Dockerfile`, attach a volume at `/data`, and set the env vars above.
3. Open `https://<host>/` (landing page) and `https://<host>/healthz`.
4. In the Linq sandbox, point the webhook at `https://<host>/webhooks/linq`.
5. Text the number from a real phone. Check that the first reply has no link and that the plan link
   arrives in a separate text.

## Rollback

Redeploy the previous image. The SQLite file on the volume is forward compatible (JSON blobs plus
`CREATE TABLE IF NOT EXISTS`), so a rollback keeps plans and chats.
