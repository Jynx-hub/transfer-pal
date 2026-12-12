"""Vercel defaults: writable /tmp DB and public https plan links, only when VERCEL is set."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

from transfer_pal.config import DEFAULT_DB_PATH, Settings

ROOT = Path(__file__).resolve().parent.parent


def test_off_vercel_defaults_are_unchanged():
    s = Settings.from_env({"VERCEL_URL": "ignored.vercel.app"})
    assert s.db_path == DEFAULT_DB_PATH
    assert s.public_base_url == "http://localhost:8000"


def test_vercel_uses_tmp_db_and_public_url_not_vercel_aliases():
    # VERCEL_URL / VERCEL_PROJECT_PRODUCTION_URL can be internal aliases; texted links must not use them.
    s = Settings.from_env({
        "VERCEL": "1",
        "VERCEL_PROJECT_PRODUCTION_URL": "internal-alias.vercel.app",
        "VERCEL_URL": "transfer-pal-abc123.vercel.app",
    })
    assert s.db_path == "/tmp/transfer-pal.db"
    assert s.public_base_url == "https://transfer-pal-puce.vercel.app"
    assert Settings.from_env({"VERCEL": "1"}).public_base_url == "https://transfer-pal-puce.vercel.app"


def test_explicit_env_wins_on_vercel():
    s = Settings.from_env({
        "VERCEL": "1",
        "VERCEL_URL": "transfer-pal-abc123.vercel.app",
        "PUBLIC_BASE_URL": "https://pal.example.com/",
        "TRANSFER_PAL_DB": "/tmp/other.db",
    })
    assert s.public_base_url == "https://pal.example.com"
    assert s.db_path == "/tmp/other.db"


def _load_entry():
    spec = importlib.util.spec_from_file_location("vercel_entry", ROOT / "api/index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _call(path):
    seen = {}

    async def inner(scope, receive, send):
        seen["path"] = scope["path"]

    entry = _load_entry()
    entry.fastapi_app = inner
    asyncio.run(entry.app({"type": "http", "path": path}, None, None))
    return seen["path"]


def test_entry_exports_asgi_app_and_keeps_paths():
    entry = _load_entry()
    from transfer_pal.app import app as fastapi_app

    assert entry.fastapi_app is fastapi_app
    assert _call("/healthz") == "/healthz"
    assert _call("/plan/x") == "/plan/x"
    assert _call("/api/index/webhooks/linq") == "/webhooks/linq"
    assert _call("/api/index") == "/"
