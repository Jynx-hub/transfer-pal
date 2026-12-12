"""Per-contact rate limit (TASKS Day 6)."""

from __future__ import annotations

from transfer_pal.config import Settings
from transfer_pal.limits import RateLimiter
from transfer_pal.parsing import RuleBasedParser

from .conftest import make_services


class Clock:
    t = 0.0

    def __call__(self) -> float:
        return self.t


def test_limiter_window_warn_then_drop():
    clock = Clock()
    rl = RateLimiter(3, window=600, clock=clock)
    assert [rl.check("a") for _ in range(3)] == ["ok"] * 3
    assert rl.check("a") == "warn" and rl.check("a") == "drop"
    assert rl.check("b") == "ok"  # per contact
    clock.t = 601
    assert rl.check("a") == "ok"
    assert RateLimiter(0).check("a") == "ok"  # 0 = off


def test_bot_warns_once_and_stops_parsing():
    svc = make_services(rate_limit_per_10_min=3)
    calls = []

    class Spy(RuleBasedParser):
        def parse(self, text, today):
            calls.append(text)
            return super().parse(text, today)

    svc.bot.parser = Spy()
    for _ in range(6):
        svc.bot.handle_inbound("+1", "+1", "what's left?")
    msgs = svc.messenger.messages_for("+1")
    assert sum("faster than I can look things up" in m for m in msgs) == 1
    assert len(calls) == 3  # texts over the limit never reach the parser
    assert svc.store.message_count("+1", "inbound") == 6  # still counted for the sandbox rules


def test_rate_limit_setting():
    assert Settings.from_env({}).rate_limit_per_10_min == 20
    assert Settings.from_env({"RATE_LIMIT_PER_10_MIN": "5"}).rate_limit_per_10_min == 5
