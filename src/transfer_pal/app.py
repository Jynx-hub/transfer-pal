"""FastAPI app: Linq webhook, plan pages, and mock-only dev endpoints."""

from __future__ import annotations

import json
import logging

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse

from .linq import MockAdapter, parse_linq_webhook, verify_linq_signature
from .models import PlanEvent
from .services import Services, build_services

log = logging.getLogger(__name__)


def create_app(services: Services | None = None) -> FastAPI:
    svc = services or build_services()
    app = FastAPI(title="Transfer Pal", version="0.1.0")
    app.state.services = svc

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "mode": svc.settings.mode}

    @app.post("/webhooks/linq")
    async def linq_webhook(request: Request, background: BackgroundTasks) -> dict:
        body = await request.body()
        secret = svc.settings.linq_webhook_secret
        if secret and not verify_linq_signature(body, request.headers.get("x-linq-signature"), secret):
            raise HTTPException(status_code=401, detail="bad signature")
        if not secret and not svc.settings.is_mock:
            raise HTTPException(status_code=503, detail="LINQ_WEBHOOK_SECRET is not set")
        try:
            payload = json.loads(body or b"{}")
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="invalid JSON")
        msg = parse_linq_webhook(payload) if isinstance(payload, dict) else None
        if msg is None:
            return {"ok": True, "ignored": True}
        # Return fast; the bot sends its "Checking..." reply first, then the results.
        background.add_task(svc.bot.handle_inbound, msg.chat_id, msg.sender, msg.text)
        return {"ok": True}

    @app.get("/plan/{plan_id}", response_class=HTMLResponse)
    def plan_page(plan_id: str) -> HTMLResponse:
        plan = svc.store.get_plan(plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="plan not found")
        return HTMLResponse(svc.plan_builder.render_html(plan))

    if svc.settings.is_mock:

        @app.post("/dev/plans/{plan_id}/events")
        def plan_event(plan_id: str, event: PlanEvent) -> dict:
            try:
                changes = svc.bot.handle_plan_event(plan_id, event)
            except KeyError:
                raise HTTPException(status_code=404, detail="plan not found")
            return {"ok": True, "changes": [c.model_dump() for c in changes]}

        @app.get("/dev/outbox")
        def outbox() -> list[dict]:
            m = svc.messenger
            return [vars(x) for x in m.outbox] if isinstance(m, MockAdapter) else []

    return app


app = create_app()
