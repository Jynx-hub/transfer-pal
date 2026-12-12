"""Inbound text length cap (review B9)."""

from __future__ import annotations

from transfer_pal.config import Settings
from transfer_pal.linq import contains_link
from transfer_pal.parsing import RuleBasedParser

from .conftest import make_services
from .test_conversation import ASK, STUDENT


class CountingParser(RuleBasedParser):
    calls = 0

    def parse(self, text, today):
        CountingParser.calls += 1
        return super().parse(text, today)


def test_long_text_gets_friendly_reply_and_is_not_parsed():
    svc = make_services()
    svc.bot.parser = CountingParser()
    svc.bot.handle_inbound(STUDENT, STUDENT, "humanities " * 500)
    reply = svc.messenger.messages_for(STUDENT)[-1]
    assert "long one" in reply and "1000 characters" in reply
    assert not contains_link(reply)  # can be the first outbound message
    assert CountingParser.calls == 0
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)  # the conversation still works afterwards
    assert svc.messenger.messages_for(STUDENT)[-1].endswith("Reply 1-3")


def test_cap_is_configurable():
    assert Settings.from_env({"MAX_TEXT_CHARS": "50"}).max_text_chars == 50
    assert Settings.from_env({"MAX_TEXT_CHARS": "lots"}).max_text_chars == 1000
    svc = make_services(max_text_chars=50)
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)  # 85 chars
    assert "under 50 characters" in svc.messenger.messages_for(STUDENT)[-1]


def test_plan_links_follow_port_and_public_base_url():
    assert Settings.from_env({}).public_base_url == "http://localhost:8000"
    assert Settings.from_env({"PORT": "9000"}).public_base_url == "http://localhost:9000"
    env = {"PORT": "9000", "PUBLIC_BASE_URL": "https://pal.example.com/"}
    assert Settings.from_env(env).public_base_url == "https://pal.example.com"
    assert Settings.from_env({"PUBLIC_BASE_URL": "pal.example.com"}).public_base_url == "https://pal.example.com"
    assert Settings.from_env({"PORT": "abc"}).public_base_url == "http://localhost:8000"

    svc = make_services(public_base_url=Settings.from_env({"PORT": "8123"}).public_base_url)
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "1")
    assert svc.messenger.messages_for(STUDENT)[-1].split()[-1].startswith("http://localhost:8123/plan/t1.")
