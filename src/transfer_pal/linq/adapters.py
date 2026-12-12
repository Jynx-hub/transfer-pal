"""Messaging adapters. Every adapter routes through LinqSandboxGuard."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

import httpx

from ..logs import chat_ref, log_event
from .rules import LinqSandboxGuard

log = logging.getLogger(__name__)


@dataclass
class InboundMessage:
    chat_id: str
    sender: str
    text: str
    message_id: str | None = None  # for webhook dedupe; None when the payload carries no id


@dataclass
class OutboundMessage:
    chat_id: str
    text: str
    sent_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class MessagingAdapter(ABC):
    def __init__(self, guard: LinqSandboxGuard) -> None:
        self.guard = guard

    def receive(self, chat_id: str, sender: str) -> None:
        """Register an inbound text (enforces the contact limit)."""
        self.guard.on_inbound(chat_id, sender)

    def send(self, chat_id: str, text: str) -> None:
        """Send a text. Raises a LinqRuleViolation before delivery if it breaks a sandbox rule."""
        self.guard.check_outbound(chat_id, text)
        self._deliver(chat_id, text)
        self.guard.on_outbound(chat_id)
        log_event(log, "outbound", chat=chat_ref(chat_id), chars=len(text), adapter=type(self).__name__)

    @abstractmethod
    def _deliver(self, chat_id: str, text: str) -> None: ...


class MockAdapter(MessagingAdapter):
    """Collects outbound messages in memory. Used by tests, the demo and the CLI."""

    def __init__(
        self, guard: LinqSandboxGuard, on_deliver: Callable[[OutboundMessage], None] | None = None
    ) -> None:
        super().__init__(guard)
        self.outbox: list[OutboundMessage] = []
        self._on_deliver = on_deliver

    def _deliver(self, chat_id: str, text: str) -> None:
        msg = OutboundMessage(chat_id=chat_id, text=text)
        self.outbox.append(msg)
        if self._on_deliver:
            self._on_deliver(msg)

    def messages_for(self, chat_id: str) -> list[str]:
        return [m.text for m in self.outbox if m.chat_id == chat_id]


class LinqAdapter(MessagingAdapter):
    """Sends iMessages through Linq's iMessage Partner API v3 (Merry Shipmas event sandbox).

    Config: LINQ_API_BASE (https://api.linqapp.com/api/partner/v3), LINQ_API_KEY. Replies go into
    the chat the student texted from, so no sender number is sent; `from_number` is accepted only
    to keep the constructor signature stable.
    """

    def __init__(
        self,
        guard: LinqSandboxGuard,
        api_base: str,
        api_key: str,
        from_number: str = "",
        client: httpx.Client | None = None,
    ) -> None:
        super().__init__(guard)
        if not (api_base and api_key):
            raise ValueError("LinqAdapter needs LINQ_API_BASE and LINQ_API_KEY")
        self._api_base = api_base.rstrip("/")
        self._api_key = api_key
        self._from_number = from_number
        self._client = client or httpx.Client(timeout=10.0)

    def _deliver(self, chat_id: str, text: str) -> None:
        resp = self._client.post(
            f"{self._api_base}/chats/{chat_id}/messages",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={"message": {"parts": [{"type": "text", "value": text}]}},
        )
        resp.raise_for_status()


def _whsec_key(secret: str) -> bytes | None:
    try:
        return base64.b64decode(secret.removeprefix("whsec_"), validate=True)
    except (binascii.Error, ValueError):
        return None


def verify_linq_signature(
    body: bytes,
    headers: Mapping[str, str],
    secret: str,
    now: float | None = None,
    tolerance_s: int = 300,
) -> bool:
    """Verify a Linq webhook.

    Standard Webhooks (`webhook-id`, `webhook-timestamp`, `webhook-signature: v1,<base64> ...`):
    base64 HMAC-SHA256 of "{id}.{timestamp}.{body}" keyed with the base64-decoded `whsec_` secret,
    timestamp within `tolerance_s` of now. Only when no `webhook-signature` header is present, the
    legacy `X-Webhook-Signature` / `X-Linq-Signature` (hex HMAC-SHA256 of the body keyed with the
    secret string, optional "sha256=" prefix) is accepted.
    """
    if not secret:
        return False
    h = {str(k).lower(): str(v) for k, v in headers.items()}
    signature = h.get("webhook-signature", "").strip()
    if signature:
        msg_id, timestamp = h.get("webhook-id", "").strip(), h.get("webhook-timestamp", "").strip()
        if not (msg_id and timestamp):
            return False
        try:
            ts = int(timestamp)
        except ValueError:
            return False
        if abs((time.time() if now is None else now) - ts) > tolerance_s:
            return False
        key = _whsec_key(secret)
        if not key:
            return False
        signed = f"{msg_id}.{timestamp}.".encode() + body
        expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest())
        for entry in signature.split():
            version, _, sig = entry.partition(",")
            if version == "v1" and hmac.compare_digest(expected, sig.encode()):
                return True
        return False

    legacy = (h.get("x-webhook-signature") or h.get("x-linq-signature") or "").strip()
    if not legacy:
        return False
    expected_hex = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest().encode()
    return hmac.compare_digest(expected_hex, legacy.removeprefix("sha256=").lower().encode())


def _dig(obj: Any, *paths: str) -> Any:
    for path in paths:
        cur = obj
        for part in path.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur not in (None, ""):
            return cur
    return None


_INBOUND_EVENTS = {"message.received", "message.inbound", "message"}


def _text_from_parts(parts: Any) -> str | None:
    if not isinstance(parts, list):
        return None
    return " ".join(
        str(p.get("value") or p.get("text") or "")
        for p in parts
        if isinstance(p, dict) and p.get("type", "text") == "text"
    ).strip()


def parse_linq_webhook(payload: dict[str, Any]) -> InboundMessage | None:
    """Pull (chat_id, sender, text) out of a Linq `message.received` webhook.

    Handles webhook_version 2026-02-03 (`event_type`, `data.chat.id`, `data.sender_handle`,
    `data.parts`) and 2025-01-01 (`data.chat_id`, `data.from`, `data.message.parts`), plus a few
    older tolerant shapes. Returns None for anything that is not inbound user text: other event
    types (message.sent/delivered/read/failed, reactions...), outbound messages and our own sends.
    """
    event = str(
        payload.get("event_type") or payload.get("event") or payload.get("type") or "message.received"
    )
    if event not in _INBOUND_EVENTS:
        return None
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if str(data.get("direction") or "inbound").lower() != "inbound":
        return None
    if _dig(data, "is_from_me", "message.is_from_me", "sender_handle.is_me"):
        return None
    sender = _dig(data, "sender_handle.handle", "from", "sender", "handle", "message.from", "sender.handle")
    chat_id = _dig(data, "chat_id", "chat.id", "message.chat_id") or sender
    text = _dig(data, "text", "body", "message.text", "message.body")
    if text is None:
        text = _text_from_parts(data.get("parts"))
    if text is None:
        text = _text_from_parts(_dig(data, "message.parts"))
    # Reject odd types instead of str()-ing them: a list "from" would burn one of the 100
    # sandbox contact slots, and a dict "text" would be parsed as "{'a': 1}".
    if isinstance(chat_id, int) and not isinstance(chat_id, bool):
        chat_id = str(chat_id)
    if not all(isinstance(v, str) and v.strip() for v in (sender, chat_id, text)):
        return None
    if len(sender) > 64 or len(chat_id) > 128:
        return None
    # Linq retries reuse the message id; the envelope's event_id is the fallback.
    message_id = (
        _dig(data, "id", "message.id", "message_id", "message.guid", "guid")
        or payload.get("event_id")
        or payload.get("id")
    )
    if not isinstance(message_id, (str, int)) or isinstance(message_id, bool):
        message_id = None
    return InboundMessage(
        chat_id=str(chat_id),
        sender=str(sender),
        text=str(text),
        message_id=str(message_id) if message_id not in (None, "") else None,
    )
