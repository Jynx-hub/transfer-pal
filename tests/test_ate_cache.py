"""ATE result cache with a TTL behind the AteAdapter interface (mock source)."""

from __future__ import annotations

import pytest

from transfer_pal.ate import AteUnavailable, CachedAteAdapter, FixtureAteAdapter
from transfer_pal.config import Settings
from transfer_pal.store import InMemoryStore, SqliteStore

from .conftest import make_services
from .test_conversation import ASK, STUDENT


class Counting:
    def __init__(self, fail: bool = False) -> None:
        self.inner = FixtureAteAdapter("https://ate.example/")
        self.source_url = self.inner.source_url
        self.calls = 0
        self.fail = fail

    def lookup(self, college_key):
        self.calls += 1
        if self.fail:
            raise AteUnavailable("down")
        return self.inner.lookup(college_key)


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


@pytest.mark.parametrize("make_store", [InMemoryStore, lambda: None])
def test_cache_hits_until_ttl(tmp_path, make_store):
    store = make_store() or SqliteStore(str(tmp_path / "c.db"))
    inner, clock = Counting(), Clock()
    ate = CachedAteAdapter(inner, store, ttl_seconds=60, clock=clock)
    first = ate.lookup("dallas")
    assert ate.lookup("dallas") == first and inner.calls == 1
    assert ate.source_url == "https://ate.example/"
    clock.t += 61
    ate.lookup("dallas")
    assert inner.calls == 2 and (ate.hits, ate.misses) == (1, 2)
    ate.lookup("acc")
    assert inner.calls == 3  # per institution


def test_failures_are_not_cached():
    inner = Counting(fail=True)
    ate = CachedAteAdapter(inner, InMemoryStore(), ttl_seconds=60)
    for _ in range(2):
        with pytest.raises(AteUnavailable):
            ate.lookup("dallas")
    assert inner.calls == 2


def test_cache_survives_restart(tmp_path):
    db = str(tmp_path / "c.db")
    CachedAteAdapter(Counting(), SqliteStore(db), ttl_seconds=60).lookup("dallas")
    inner = Counting()
    rows = CachedAteAdapter(inner, SqliteStore(db), ttl_seconds=10**9).lookup("dallas")
    assert inner.calls == 0 and rows and rows[0].sample_data is True


def test_services_wrap_ate_in_cache_and_repeat_questions_hit_it():
    svc = make_services()
    assert isinstance(svc.ate, CachedAteAdapter)
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    assert svc.ate.hits >= 1 and svc.ate.misses == 1
    assert not isinstance(make_services(ate_cache_ttl_hours=0).ate, CachedAteAdapter)
    assert Settings.from_env({"ATE_CACHE_TTL_HOURS": "2"}).ate_cache_ttl_hours == 2
