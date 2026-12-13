"""Merry Shipmas "Connect your app": count each outside texter, keyed by a hashed sender id.

A port of the official Node snippet. The webhook runs it as a background task after the reply;
it never raises and never logs the ingest key, the raw sender handle, or the request body.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import urllib.error
import urllib.request

log = logging.getLogger(__name__)

INGEST_URL = "https://app.merryshipmas.com/api/v1/public/users"
PROJECT_ID = "transfer-pal-c35b07"
CHANNEL = "linq"
TIMEOUT = 3

WARN_NO_KEY = "Shipmas Linq tracking: Set MS_INGEST_KEY on your server from Connect your app."
WARN_HTTP = "Shipmas Linq tracking: HTTP error. Check the project and ingest key."
WARN_NETWORK = "Shipmas Linq tracking: Network error. Check server connectivity."

_warned: set[str] = set()
_warned_lock = threading.Lock()


def _warn_once(message: str) -> None:
    with _warned_lock:
        if message in _warned:
            return
        _warned.add(message)
    log.warning(message)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: urllib then raises HTTPError for the 3xx, which counts as an HTTP error."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def hashed_person_id(key: str, sender: str) -> str:
    message = f"{PROJECT_ID}:{CHANNEL}:{sender.strip()}"
    return "u_" + hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()[:24]


def _post(url: str, body: bytes, headers: dict[str, str]) -> int:
    """POST and return the status code. Isolated so tests can stub the network."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with _opener.open(req, timeout=TIMEOUT) as resp:
        return resp.status


def track_shipmas_user(sender: str) -> None:
    try:
        handle = (sender or "").strip()
        if not handle:
            return
        key = (os.environ.get("MS_INGEST_KEY") or "").strip()
        if not key:
            _warn_once(WARN_NO_KEY)
            return
        body = json.dumps({
            "project_id": PROJECT_ID,
            "channel": CHANNEL,
            "hashed_person_id": hashed_person_id(key, handle),
        }).encode()
        headers = {"Content-Type": "application/json", "X-MS-Ingest-Key": key}
        try:
            status = _post(INGEST_URL, body, headers)
        except urllib.error.HTTPError:
            _warn_once(WARN_HTTP)
            return
        except Exception:  # URLError, timeout, connection reset, ...
            _warn_once(WARN_NETWORK)
            return
        if not 200 <= status < 300:
            _warn_once(WARN_HTTP)
    except Exception:
        _warn_once(WARN_NETWORK)
