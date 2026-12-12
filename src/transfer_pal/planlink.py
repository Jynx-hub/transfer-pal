"""Stateless plan links: the plan travels inside the URL as a compact signed token.

On Vercel every instance has its own /tmp database, so a plan saved by one instance is missing
on the next. Instead of looking the plan up, /plan/<token> rebuilds it from the token itself:

    "t1." + base64url(zlib(compact JSON)) + "." + base64url(HMAC-SHA256(key, payload)[:16])

The compact JSON keeps only what the page renders: no chat id (so no phone number), no
alternatives or exclusions, no default values, the last 8 history lines, and URLs that the
catalog can rebuild are dropped. Decoding never raises: anything tampered, forged, oversized
or malformed comes back as None and the caller shows the 404 page.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import zlib
from typing import Any

from pydantic import ValidationError

from .catalog import core_display, get_college
from .models import Plan

PREFIX = "t1."
SIG_BYTES = 16
MAX_TOKEN_CHARS = 8 * 1024
MAX_JSON_BYTES = 256 * 1024
HISTORY_KEPT = 8


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(key: bytes, payload: str) -> bytes:
    return hmac.new(key, payload.encode("ascii"), hashlib.sha256).digest()[:SIG_BYTES]


def _compact(plan: Plan, ate_source_url: str) -> dict[str, Any]:
    data = plan.model_dump(exclude_defaults=True)
    data.pop("chat_id", None)  # identifies the student's chat (and so their number): never in a link
    data.pop("created_at", None)  # not rendered
    if plan.history:
        data["history"] = plan.history[-HISTORY_KEPT:]
    for req in data.get("requirements", []):
        req.pop("alternatives", None)
        req.pop("excluded", None)
        if req.get("kind") == "core" and req.get("label") == core_display(req.get("code", "")):
            req.pop("label")
        opt = req.get("chosen")
        if not opt:
            continue
        college = get_college(opt.get("college_key"))
        opt.setdefault("modality", None)  # keep an explicit null: decode fills a missing one from the plan
        for name, same in (
            ("class_search_url", college.class_search_url if college else None),
            ("college_name", college.name if college else None),
            ("ate_source_url", ate_source_url),
            ("term", plan.term),
            ("modality", plan.modality),
        ):
            if opt.get(name) == same:
                opt.pop(name)
        for name in ("price_usd", "base_price_usd"):
            if isinstance(opt.get(name), float) and opt[name].is_integer():
                opt[name] = int(opt[name])
    return data


def _expand(data: Any, ate_source_url: str) -> Any:
    if not isinstance(data, dict):
        return data
    data.setdefault("chat_id", "")
    data.setdefault("created_at", "")
    term, modality = data.get("term", ""), data.get("modality")
    reqs = data.get("requirements")
    for req in reqs if isinstance(reqs, list) else []:
        if not isinstance(req, dict):
            continue
        if req.get("kind") == "core" and "label" not in req and isinstance(req.get("code"), str):
            req["label"] = core_display(req["code"])
        opt = req.get("chosen")
        if not isinstance(opt, dict):
            continue
        college = get_college(opt.get("college_key")) if isinstance(opt.get("college_key"), str) else None
        if college:
            opt.setdefault("class_search_url", college.class_search_url)
            opt.setdefault("college_name", college.name)
        opt.setdefault("ate_source_url", ate_source_url)
        opt.setdefault("term", term)
        opt.setdefault("modality", modality)
    return data


def encode_plan(plan: Plan, key: bytes, ate_source_url: str = "") -> str:
    raw = json.dumps(_compact(plan, ate_source_url), separators=(",", ":"), ensure_ascii=False)
    payload = _b64(zlib.compress(raw.encode("utf-8"), 9))
    return f"{PREFIX}{payload}.{_b64(_sign(key, payload))}"


def decode_plan(token: str, key: bytes, ate_source_url: str = "") -> Plan | None:
    """The plan in a token, or None if it is malformed, oversized, or not signed with `key`."""
    try:
        if not token.startswith(PREFIX) or len(token) > MAX_TOKEN_CHARS:
            return None
        payload, _, sig = token[len(PREFIX):].partition(".")
        if not payload or not sig:
            return None
        if not hmac.compare_digest(_unb64(sig), _sign(key, payload)):
            return None
        inflater = zlib.decompressobj()
        raw = inflater.decompress(_unb64(payload), MAX_JSON_BYTES)
        if inflater.unconsumed_tail or not inflater.eof:
            return None  # bigger than the cap (a zlib bomb) or truncated
        data = _expand(json.loads(raw.decode("utf-8")), ate_source_url)
        return Plan.model_validate(data)
    except (ValueError, TypeError, binascii.Error, zlib.error, ValidationError, UnicodeError):
        return None


def is_token(plan_id: str) -> bool:
    return plan_id.startswith(PREFIX)
