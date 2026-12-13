"""FastAPI app: Linq webhook, plan pages, and mock-only dev endpoints."""

from __future__ import annotations

import json
import logging

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__

from .logs import configure_logging, log_event
from .linq import MockAdapter, parse_linq_webhook, verify_linq_signature
from .models import PlanEvent
from .plan import LocalPlanPage
from .planlink import is_token
from .services import Services, build_services
from .shipmas import track_shipmas_user
from .web import SAMPLE_BADGE, SAMPLE_PLAN_ID, build_sample_plan, render_landing, render_not_found

log = logging.getLogger(__name__)

# Paths that answer JSON, so a 404 there stays JSON for API clients.
API_PREFIXES = ("/webhooks", "/dev", "/health", "/docs", "/redoc", "/openapi")
TOKEN_CACHE = "private, max-age=300"  # a token's plan never changes; a new revision is a new link
STORED_CACHE = "private, no-cache"


def create_app(services: Services | None = None) -> FastAPI:
    svc = services or build_services()
    configure_logging()
    # API docs are handy locally; a public real-mode server doesn't need to advertise them.
    docs = {} if svc.settings.is_mock else {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(title="Transfer Pal", version=__version__, **docs)
    app.state.services = svc

    @app.exception_handler(StarletteHTTPException)
    async def not_found_page(request: Request, exc: StarletteHTTPException):
        # People reach unknown pages from texts and browsers: give them a page, not raw JSON.
        if (
            exc.status_code == 404
            and request.method in ("GET", "HEAD")
            and not request.url.path.startswith(API_PREFIXES)
        ):
            return HTMLResponse(
                render_not_found("That page isn't here", "The link may be mistyped, or the page moved."),
                status_code=404,
            )
        return await http_exception_handler(request, exc)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)  # pages carry an inline SVG icon

    @app.get("/", response_class=HTMLResponse)
    def landing() -> HTMLResponse:
        return HTMLResponse(render_landing(svc.settings))

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "mode": svc.settings.mode}

    @app.get("/healthz")
    def healthz() -> dict:
        """Liveness + a cheap store round trip, for a host's health check."""
        svc.store.get_plan(SAMPLE_PLAN_ID)
        return {"ok": True, "mode": svc.settings.mode, "version": __version__}

    @app.post("/webhooks/linq")
    async def linq_webhook(request: Request, background: BackgroundTasks) -> dict:
        body = await request.body()
        secret = svc.settings.linq_webhook_secret
        if secret and not verify_linq_signature(body, request.headers, secret):
            raise HTTPException(status_code=401, detail="bad signature")
        if not secret and not svc.settings.is_mock:
            raise HTTPException(status_code=503, detail="LINQ_WEBHOOK_SECRET is not set")
        try:
            payload = json.loads(body or b"{}")
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="invalid JSON")
        msg = parse_linq_webhook(payload) if isinstance(payload, dict) else None
        if msg is None:
            log_event(log, "webhook_ignored", bytes=len(body))
            return {"ok": True, "ignored": True}
        # Linq retries a webhook it thinks failed; a replay must not re-run the conversation.
        if msg.message_id and not svc.store.claim_message(f"linq:{msg.message_id}"):
            log_event(log, "webhook_duplicate")
            return {"ok": True, "duplicate": True}
        # Return fast; the bot sends its "Checking..." reply first, then the results.
        background.add_task(svc.bot.handle_inbound, msg.chat_id, msg.sender, msg.text)
        # Count the texter for Merry Shipmas. Queued after the reply so it can never delay or
        # break it; a background task (not a thread) so serverless doesn't freeze it mid-POST.
        background.add_task(track_shipmas_user, msg.sender)
        return {"ok": True}

    @app.get(f"/plan/{SAMPLE_PLAN_ID}", response_class=HTMLResponse)
    def sample_plan_page() -> HTMLResponse:
        page = LocalPlanPage(svc.settings.public_base_url)
        return HTMLResponse(page.render_html(build_sample_plan(), badge=SAMPLE_BADGE))

    @app.get("/plan/{plan_id}", response_class=HTMLResponse)
    def plan_page(plan_id: str) -> HTMLResponse:
        # New links carry the plan as a signed token, so they open on any instance; older
        # links are plain ids looked up in this instance's store.
        token = is_token(plan_id)
        plan = svc.plan_builder.decode(plan_id) if token else svc.store.get_plan(plan_id)
        if plan is None:
            # Students open these links from iMessage: give them a page, not raw JSON.
            return HTMLResponse(render_not_found(), status_code=404)
        headers = {"Cache-Control": TOKEN_CACHE if token else STORED_CACHE}
        return HTMLResponse(svc.plan_builder.render_html(plan), headers=headers)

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
