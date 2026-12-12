"""Vercel serverless entry: exposes the FastAPI app as a top-level ASGI `app`.

vercel.json rewrites every path here. Vercel normally passes the original request path
through, but if a rewrite ever surfaces as /api/index/<path>, strip that prefix so
FastAPI routes like /healthz, /plan/<id> and /webhooks/linq still match.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from transfer_pal.app import app as fastapi_app  # noqa: E402

_PREFIXES = ("/api/index.py", "/api/index")


async def app(scope, receive, send):
    if scope["type"] in ("http", "websocket"):
        path = scope.get("path", "")
        for prefix in _PREFIXES:
            if path == prefix or path.startswith(prefix + "/"):
                new_path = path[len(prefix):] or "/"
                scope = {**scope, "path": new_path, "raw_path": new_path.encode()}
                break
    await fastapi_app(scope, receive, send)
