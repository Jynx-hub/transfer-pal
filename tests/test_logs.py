"""Structured logs carry no message bodies, phone numbers or secrets (TASKS Day 6)."""

from __future__ import annotations

import json
import logging

from fastapi.testclient import TestClient

from transfer_pal.app import create_app
from transfer_pal.logs import JsonFormatter, chat_ref, configure_logging, log_event

from .conftest import make_services

PHONE = "+15125557777"
SECRET_TEXT = "need humanities online zebra-canary-4471"


def _all_log_text(records) -> str:
    fmt = JsonFormatter()
    return "\n".join(fmt.format(r) for r in records)


def test_conversation_logs_have_no_bodies_or_numbers(caplog):
    caplog.set_level(logging.DEBUG, logger="transfer_pal")
    svc = make_services(max_text_chars=60)
    client = TestClient(create_app(svc))
    hook = lambda text, mid: {"data": {"from": PHONE, "text": text, "message_id": mid}}  # noqa: E731
    client.post("/webhooks/linq", json=hook(SECRET_TEXT, "m1"))
    client.post("/webhooks/linq", json=hook("1", "m2"))
    client.post("/webhooks/linq", json=hook("1", "m2"))  # duplicate
    client.post("/webhooks/linq", json=hook("x" * 80 + " zebra-canary-4471", "m3"))  # too long

    text = _all_log_text(caplog.records)
    events = [r.getMessage() for r in caplog.records]
    assert {"inbound", "outbound", "webhook_duplicate", "text_too_long"} <= set(events)
    assert "zebra-canary" not in text and "humanities online" not in text
    assert PHONE not in text and PHONE.lstrip("+") not in text
    assert chat_ref(PHONE) in text  # correlatable within the run


def test_every_line_is_json():
    record = logging.LogRecord("transfer_pal.x", logging.INFO, __file__, 1, "inbound", None, None)
    record.fields = {"chat": "c_abc", "chars": 12}
    line = json.loads(JsonFormatter().format(record))
    assert line["event"] == "inbound" and line["chars"] == 12 and line["level"] == "info"


def test_chat_ref_is_stable_in_process_and_not_a_plain_hash():
    import hashlib

    assert chat_ref(PHONE) == chat_ref(PHONE) != chat_ref("+15125550000")
    assert chat_ref(PHONE)[2:] not in hashlib.sha256(PHONE.encode()).hexdigest()


def test_configure_logging_is_idempotent():
    configure_logging()
    configure_logging()
    handlers = [h for h in logging.getLogger("transfer_pal").handlers if getattr(h, "_transfer_pal_json", False)]
    assert len(handlers) == 1


def test_log_event_helper(caplog):
    caplog.set_level(logging.INFO, logger="transfer_pal")
    log_event(logging.getLogger("transfer_pal.test"), "hello", n=1)
    assert caplog.records[-1].fields == {"n": 1}
