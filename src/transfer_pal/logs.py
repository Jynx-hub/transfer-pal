"""Structured JSON logs. Never log message bodies, phone numbers or secrets.

Chats are logged as `chat_ref(chat_id)`: an HMAC with a per-process random key, so lines from one
run can be correlated but a phone number can't be recovered by hashing every possible number.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import sys
from datetime import datetime, timezone
from typing import Any

_REF_KEY = secrets.token_bytes(16)
_HANDLER_FLAG = "_transfer_pal_json"


def chat_ref(chat_id: str) -> str:
    return "c_" + hmac.new(_REF_KEY, chat_id.encode(), hashlib.sha256).hexdigest()[:10]


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: Any) -> None:
    """Log one event with flat, non-sensitive fields (counts, kinds, refs; never text)."""
    logger.log(level, event, extra={"fields": fields})


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
        }
        out.update(getattr(record, "fields", {}) or {})
        if record.exc_info:
            out["error"] = record.exc_info[0].__name__ if record.exc_info[0] else "unknown"
        return json.dumps(out, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    """One JSON handler on the package logger. Safe to call more than once."""
    logger = logging.getLogger("transfer_pal")
    if any(getattr(h, _HANDLER_FLAG, False) for h in logger.handlers):
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    setattr(handler, _HANDLER_FLAG, True)
    logger.addHandler(handler)
    logger.setLevel(level)
