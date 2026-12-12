"""Messaging adapters. Every adapter routes through LinqSandboxGuard."""

from __future__ import annotations

import hashlib
import hmac
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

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
    """Sends iMessages through Linq's API (Merry Shipmas event sandbox).

    TODO(real): confirm the Linq send endpoint path and payload shape against the sandbox docs
    once Steven signs in, then delete this note. Config: LINQ_API_BASE, LINQ_API_KEY,
    LINQ_FROM_NUMBER.
    """

    def __init__(
        self,
        guard: LinqSandboxGuard,
        api_base: str,
        api_key: str,
        from_number: str,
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
        # TODO(real): verify path + body with the Linq sandbox docs.
        resp = self._client.post(
            f"{self._api_base}/chats/{chat_id}/messages",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={"from": self._from_number, "text": text},
        )
        resp.raise_for_status()


def verify_linq_signature(body: bytes, signature: str | None, secret: str) -> bool:
    """HMAC-SHA256 hex digest of the raw body.

    TODO(real): confirm Linq's signature header name and scheme (assumed `X-Linq-Signature`,
    hex HMAC-SHA256, optional "sha256=" prefix).
    """
    if not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.removeprefix("sha256="))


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


def parse_linq_webhook(payload: dict[str, Any]) -> InboundMessage | None:
    """Pull (chat_id, sender, text) out of a Linq webhook payload.

    Tolerant of a few shapes because the sandbox payload is not pinned yet.
    TODO(real): pin this to the documented Linq "message received" event.
    Returns None for events that are not inbound user text (delivery receipts, our own sends).
    """
    event = str(payload.get("event") or payload.get("type") or "message.received")
    if "received" not in event and "inbound" not in event and event != "message":
        return None
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if _dig(data, "is_from_me", "message.is_from_me"):
        return None
    sender = _dig(data, "from", "sender", "handle", "message.from", "sender.handle")
    chat_id = _dig(data, "chat_id", "chat.id", "message.chat_id") or sender
    text = _dig(data, "text", "body", "message.text", "message.body")
    if text is None and isinstance(data.get("parts"), list):
        text = " ".join(
            str(p.get("value") or p.get("text") or "") for p in data["parts"] if isinstance(p, dict)
        ).strip()
    # Reject odd types instead of str()-ing them: a list "from" would burn one of the 100
    # sandbox contact slots, and a dict "text" would be parsed as "{'a': 1}".
    if isinstance(chat_id, int) and not isinstance(chat_id, bool):
        chat_id = str(chat_id)
    if not all(isinstance(v, str) and v.strip() for v in (sender, chat_id, text)):
        return None
    if len(sender) > 64 or len(chat_id) > 128:
        return None
    # TODO(real): confirm which field carries Linq's stable message id (retries must reuse it).
    message_id = _dig(data, "message_id", "message.id", "message.guid", "guid", "id") or payload.get("id")
    return InboundMessage(
        chat_id=str(chat_id),
        sender=str(sender),
        text=str(text),
        message_id=str(message_id) if message_id not in (None, "") else None,
    )
