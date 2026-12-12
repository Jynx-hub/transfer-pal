"""State store behind an interface: in-memory (default) or SQLite."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Literal, Protocol

from .models import ChatState, Plan

Direction = Literal["inbound", "outbound"]


class StateStore(Protocol):
    def get_chat(self, chat_id: str) -> ChatState | None: ...
    def save_chat(self, chat: ChatState) -> None: ...
    def get_plan(self, plan_id: str) -> Plan | None: ...
    def save_plan(self, plan: Plan) -> None: ...
    # Linq sandbox bookkeeping
    def has_contact(self, contact: str) -> bool: ...
    def add_contact(self, contact: str) -> None: ...
    def contact_count(self) -> int: ...
    def message_count(self, chat_id: str, direction: Direction) -> int: ...
    def incr_message_count(self, chat_id: str, direction: Direction) -> None: ...
    # Webhook idempotency
    def claim_message(self, message_id: str) -> bool:
        """Record an inbound message id. True the first time, False for a replay."""
        ...
    # Small key/value cache (ATE results). Values are JSON strings.
    def cache_get(self, key: str) -> tuple[float, str] | None: ...
    def cache_put(self, key: str, stored_at: float, body: str) -> None: ...


class InMemoryStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: set[str] = set()
        self._cache: dict[str, tuple[float, str]] = {}
        self._chats: dict[str, str] = {}
        self._plans: dict[str, str] = {}
        self._contacts: set[str] = set()
        self._counts: dict[tuple[str, str], int] = {}

    def get_chat(self, chat_id: str) -> ChatState | None:
        raw = self._chats.get(chat_id)
        return ChatState.model_validate_json(raw) if raw else None

    def save_chat(self, chat: ChatState) -> None:
        self._chats[chat.chat_id] = chat.model_dump_json()

    def get_plan(self, plan_id: str) -> Plan | None:
        raw = self._plans.get(plan_id)
        return Plan.model_validate_json(raw) if raw else None

    def save_plan(self, plan: Plan) -> None:
        self._plans[plan.id] = plan.model_dump_json()

    def has_contact(self, contact: str) -> bool:
        return contact in self._contacts

    def add_contact(self, contact: str) -> None:
        self._contacts.add(contact)

    def contact_count(self) -> int:
        return len(self._contacts)

    def message_count(self, chat_id: str, direction: Direction) -> int:
        return self._counts.get((chat_id, direction), 0)

    def incr_message_count(self, chat_id: str, direction: Direction) -> None:
        key = (chat_id, direction)
        self._counts[key] = self._counts.get(key, 0) + 1

    def claim_message(self, message_id: str) -> bool:
        with self._lock:
            if message_id in self._seen:
                return False
            self._seen.add(message_id)
            return True

    def cache_get(self, key: str) -> tuple[float, str] | None:
        return self._cache.get(key)

    def cache_put(self, key: str, stored_at: float, body: str) -> None:
        self._cache[key] = (stored_at, body)


class SqliteStore:
    """Same contract as InMemoryStore, persisted to a SQLite file (JSON blobs)."""

    def __init__(self, path: str) -> None:
        self._lock = threading.Lock()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._lock, self._db:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS chats (chat_id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS plans (plan_id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS contacts (contact TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS message_counts (
                    chat_id TEXT NOT NULL, direction TEXT NOT NULL, n INTEGER NOT NULL,
                    PRIMARY KEY (chat_id, direction));
                CREATE TABLE IF NOT EXISTS seen_messages (
                    message_id TEXT PRIMARY KEY, seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS cache (
                    key TEXT PRIMARY KEY, stored_at REAL NOT NULL, body TEXT NOT NULL);
                """
            )

    def _one(self, sql: str, args: tuple) -> tuple | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    def _write(self, sql: str, args: tuple) -> None:
        with self._lock, self._db:
            self._db.execute(sql, args)

    def get_chat(self, chat_id: str) -> ChatState | None:
        row = self._one("SELECT body FROM chats WHERE chat_id = ?", (chat_id,))
        return ChatState.model_validate_json(row[0]) if row else None

    def save_chat(self, chat: ChatState) -> None:
        self._write(
            "INSERT INTO chats (chat_id, body) VALUES (?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET body = excluded.body",
            (chat.chat_id, chat.model_dump_json()),
        )

    def get_plan(self, plan_id: str) -> Plan | None:
        row = self._one("SELECT body FROM plans WHERE plan_id = ?", (plan_id,))
        return Plan.model_validate_json(row[0]) if row else None

    def save_plan(self, plan: Plan) -> None:
        self._write(
            "INSERT INTO plans (plan_id, body) VALUES (?, ?) "
            "ON CONFLICT(plan_id) DO UPDATE SET body = excluded.body",
            (plan.id, plan.model_dump_json()),
        )

    def has_contact(self, contact: str) -> bool:
        return self._one("SELECT 1 FROM contacts WHERE contact = ?", (contact,)) is not None

    def add_contact(self, contact: str) -> None:
        self._write("INSERT OR IGNORE INTO contacts (contact) VALUES (?)", (contact,))

    def contact_count(self) -> int:
        row = self._one("SELECT COUNT(*) FROM contacts", ())
        return int(row[0]) if row else 0

    def message_count(self, chat_id: str, direction: Direction) -> int:
        row = self._one(
            "SELECT n FROM message_counts WHERE chat_id = ? AND direction = ?", (chat_id, direction)
        )
        return int(row[0]) if row else 0

    def incr_message_count(self, chat_id: str, direction: Direction) -> None:
        self._write(
            "INSERT INTO message_counts (chat_id, direction, n) VALUES (?, ?, 1) "
            "ON CONFLICT(chat_id, direction) DO UPDATE SET n = n + 1",
            (chat_id, direction),
        )

    def claim_message(self, message_id: str) -> bool:
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO seen_messages (message_id) VALUES (?)", (message_id,)
            )
            return cur.rowcount == 1

    def cache_get(self, key: str) -> tuple[float, str] | None:
        row = self._one("SELECT stored_at, body FROM cache WHERE key = ?", (key,))
        return (float(row[0]), str(row[1])) if row else None

    def cache_put(self, key: str, stored_at: float, body: str) -> None:
        self._write(
            "INSERT INTO cache (key, stored_at, body) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET stored_at = excluded.stored_at, body = excluded.body",
            (key, stored_at, body),
        )


def build_store(db_path: str) -> StateStore:
    return InMemoryStore() if db_path in ("", ":memory:") else SqliteStore(db_path)
