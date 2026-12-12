"""Linq Merry Shipmas sandbox rules, enforced in code for every adapter.

1. The user must text first: no outbound message to a chat that has never sent us one.
2. The FIRST outbound message in a chat must not contain a link.
3. At most 100 distinct contacts.
"""

from __future__ import annotations

import re

from ..store import StateStore

MAX_CONTACTS = 100

LINK_RE = re.compile(
    r"(https?://|www\.)\S+"
    r"|\b[a-z0-9-]+(\.[a-z0-9-]+)*\.(com|edu|org|net|io|app|dev|ly|co|gov|me|us|link)\b(/\S*)?",
    re.IGNORECASE,
)


class LinqRuleViolation(Exception):
    """Base class: the message would break a Linq sandbox rule."""


class UserMustTextFirst(LinqRuleViolation):
    pass


class FirstMessageHasLink(LinqRuleViolation):
    pass


class ContactLimitExceeded(LinqRuleViolation):
    pass


def contains_link(text: str) -> bool:
    return LINK_RE.search(text) is not None


class LinqSandboxGuard:
    def __init__(self, store: StateStore, max_contacts: int = MAX_CONTACTS) -> None:
        self._store = store
        self.max_contacts = max_contacts

    def on_inbound(self, chat_id: str, contact: str) -> None:
        """Record an inbound text. Raises ContactLimitExceeded for a 101st new contact."""
        if not self._store.has_contact(contact):
            if self._store.contact_count() >= self.max_contacts:
                raise ContactLimitExceeded(
                    f"sandbox allows at most {self.max_contacts} contacts"
                )
            self._store.add_contact(contact)
        self._store.incr_message_count(chat_id, "inbound")

    def check_outbound(self, chat_id: str, text: str) -> None:
        if self._store.message_count(chat_id, "inbound") == 0:
            raise UserMustTextFirst("the user must text first")
        if self._store.message_count(chat_id, "outbound") == 0 and contains_link(text):
            raise FirstMessageHasLink("the first outbound message in a chat cannot contain a link")

    def on_outbound(self, chat_id: str) -> None:
        self._store.incr_message_count(chat_id, "outbound")
